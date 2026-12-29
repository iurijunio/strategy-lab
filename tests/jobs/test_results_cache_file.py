import shutil
from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace

import duckdb
from job_support import make_project, make_task
from results_reference import query_items, reference_page
from results_support import expected_lines

from strategy_lab.jobs.manage.results import search_lines
from strategy_lab.mining.files import results_cache
from strategy_lab.mining.files.round_files import round_metadata, round_paths
from strategy_lab.storage.database import open_database, write_transaction

GENES = [
    {"name": "stop", "dtype": "float64", "values": [0.1, 0.2]},
    {"name": "target", "dtype": "float64", "values": [2.0]},
    {"name": "window_start", "dtype": "int64", "values": [540, 600]},
]
MEMBERS = 3


def copied_project(source, tmp_path, name):
    root = tmp_path / name
    shutil.copytree(source.root, root)
    return SimpleNamespace(
        root=root,
        data_path=root / "data",
        task_id=source.task_id,
        lines=expected_lines(source, source.task_id),
    )


def metadata_sql(metadata):
    parts = []
    for key, value in metadata.items():
        escaped = str(value).replace("'", "''")
        parts.append(f"'{key}': '{escaped}'")
    return "{" + ", ".join(parts) + "}"


def region_query(lines):
    i = "t.i"
    j = "m.j"
    row = f"({i} * {MEMBERS} + {j})"
    start = f"(540 + ({i} % 60))"
    end = f"({start} + 30)"
    close = f"({end} + 30)"
    net = f"(0.1 + (({row}) % 1000) / 10.0)"
    drawdown = f"({net} + 5.0)"
    weekday_trades = ", ".join(
        f"CAST(1 AS INTEGER) AS weekday_trades_{day}" for day in range(1, 8)
    )
    weekday_net = ", ".join(
        f"CAST({net} / 7.0 AS DOUBLE) AS weekday_net_{day}" for day in range(1, 8)
    )
    positions = (
        'CAST(0 AS SMALLINT) AS "position_stop", '
        'CAST(0 AS SMALLINT) AS "position_target", '
        f"CAST(CASE WHEN ({i} % 2) = 0 THEN 0 ELSE 1 END AS SMALLINT) "
        'AS "position_window_start"'
    )
    return (
        "SELECT "
        f'CAST({start} AS SMALLINT) AS "start", '
        f'CAST({end} AS SMALLINT) AS "end", '
        f'CAST({close} AS SMALLINT) AS "close", '
        'CAST(15 AS UTINYINT) AS "weekday_mask", '
        f'CAST({net} AS DOUBLE) AS "net", '
        f'CAST({drawdown} AS DOUBLE) AS "drawdown", '
        + weekday_trades
        + ", "
        + weekday_net
        + ", "
        + positions
        + f" FROM range({lines}) AS t(i) CROSS JOIN range({MEMBERS}) AS m(j) "
        + "ORDER BY t.i, m.j"
    )


def lines_query(lines):
    i = "t.i"
    j = "m.j"
    leader = f"({i} * {MEMBERS})"
    net = f"(0.1 + (({leader}) % 1000) / 10.0)"
    median = f"({net} / ({net} + 5.0))"
    return (
        "SELECT "
        f'CAST({i} AS BIGINT) AS "line_index", '
        f'CAST(({i} * {MEMBERS} + {j}) AS BIGINT) AS "member_index", '
        f'CAST({leader} AS BIGINT) AS "leader", '
        f'CAST({median} AS DOUBLE) AS "median_fr", '
        f'CAST({median} AS DOUBLE) AS "best_fr", '
        f'CAST({MEMBERS} AS BIGINT) AS "member_count", '
        'CAST(TRUE AS BOOLEAN) AS "good_marker", '
        'CAST(FALSE AS BOOLEAN) AS "to_scan", '
        "CAST('best_fr_below_seed_min' AS VARCHAR) AS \"reason\" "
        f"FROM range({lines}) AS t(i) CROSS JOIN range({MEMBERS}) AS m(j) "
        "ORDER BY t.i, m.j"
    )


def large_project(tmp_path, lines=50000):
    project = make_project(tmp_path, name="large", candles=False, marker=False)
    task = make_task(
        project,
        total_rounds=1,
        result_folder="searches/alpha/channel_breakout/0001_2026-12-29",
    )
    round_key = "M5:long:points:stop_multiple:no_signal_exit"
    folder = project.data_path / task.result_folder
    regions_path, lines_path = round_paths(folder, round_key)
    regions_path.parent.mkdir(parents=True)
    with duckdb.connect(":memory:") as connection:
        connection.execute(
            f"COPY ({region_query(lines)}) TO ? "
            f"(FORMAT PARQUET, COMPRESSION ZSTD, KV_METADATA "
            f"{metadata_sql(round_metadata(round_key, 'regions', GENES))})",
            [str(regions_path)],
        )
        connection.execute(
            f"COPY ({lines_query(lines)}) TO ? "
            f"(FORMAT PARQUET, COMPRESSION ZSTD, KV_METADATA "
            f"{metadata_sql(round_metadata(round_key, 'lines'))})",
            [str(lines_path)],
        )
    with open_database(project.data_path) as database:
        with write_transaction(database) as connection:
            connection.execute(
                "INSERT INTO rounds (task_id, round_number, round_key, state, lines) "
                "VALUES (?, 1, ?, 'done', ?)",
                (task.id, round_key, lines),
            )
    return project, task


def test_large_last_page_uses_configured_cache_limit(tmp_path):
    project, task = large_project(tmp_path)
    params = query_items(page="250", page_size="200")
    payload = search_lines(project.root, task.id, params=params)
    assert payload["total_lines"] == 50000
    assert payload["total_pages"] == 250
    assert payload["page"] == 250
    assert len(payload["lines"]) == 200


def test_cache_uses_file_and_removes_it_on_eviction(
    tmp_path, multi_results, monkeypatch
):
    first = copied_project(multi_results, tmp_path, "first")
    second = copied_project(multi_results, tmp_path, "second")
    entries = OrderedDict()
    monkeypatch.setattr(results_cache, "_ENTRIES", entries)
    monkeypatch.setattr(results_cache, "MAX_CACHED_SEARCHES", 1)
    params = query_items(page="1", page_size="200")
    try:
        first_page = search_lines(first.root, first.task_id, params=params)
        expected_lines_page, expected_total, expected_pages = reference_page(
            first.lines, {}, page=1, page_size=200
        )
        assert first_page["total_lines"] == expected_total
        assert first_page["total_pages"] == expected_pages
        assert first_page["lines"] == expected_lines_page
        assert len(entries) == 1
        one = next(iter(entries.values()))
        database = Path(one.temp.name) / "results.duckdb"
        assert database.is_file()
        folder = Path(one.temp.name)
        second_page = search_lines(first.root, first.task_id, params=params)
        assert second_page == first_page
        assert len(entries) == 1
        search_lines(second.root, second.task_id, params=params)
        assert len(entries) == 1
        assert not database.exists()
        assert not folder.exists()
        again = search_lines(first.root, first.task_id, params=params)
        assert again == first_page
    finally:
        for key in list(entries):
            results_cache._drop_locked(key)
