import json

import pytest

from line_support import (
    hand_month,
    make_candle_day,
    make_single_line,
    make_task_project,
    make_task_project_for_hand,
    rewrite_metadata,
    stored_row,
)

from results_support import rewrite_parquet
from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.line import compute_line
from strategy_lab.mining.files.line_ids import format_line_id, parse_line_id
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.storage.queue.rounds import start_round


def test_line_ids_are_canonical_ascii():
    assert format_line_id(10, 532) == "10-532"
    assert format_line_id(1, 0) == "1-0"
    for round_number, line_index in ((1, 0), (10, 532), (999, 12345)):
        text = format_line_id(round_number, line_index)
        assert parse_line_id(text) == (round_number, line_index)
    for bad in (
        "",
        "1",
        "1-",
        "-1",
        "0-0",
        "01-0",
        "1-00",
        "+1-0",
        "1--0",
        " 1-0",
        "1-0 ",
        "1-0\n",
        "1 -0",
        "1-0-1",
        "a-0",
        "1-b",
        "\u0661-\u0660",
        "1-\u0660",
        "\uff11-\uff10",
        "9" * 5000 + "-0",
    ):
        assert parse_line_id(bad) is None, bad
    with pytest.raises(ValueError):
        format_line_id(0, 0)
    with pytest.raises(ValueError):
        format_line_id(1, -1)
    with pytest.raises(ValueError):
        format_line_id(True, 0)
    with pytest.raises(ValueError):
        format_line_id(1, True)


def test_unknown_and_malformed_ids_and_missing_task(tmp_path, monkeypatch):
    root, data_path, task, _, _, _ = make_task_project_for_hand(tmp_path, monkeypatch)
    for bad in ("", "1", "01-0", "1-00", "+1-0", "1-x", " 1-0", "1-0\n"):
        with pytest.raises(SlabError) as info:
            compute_line(root, task.id, bad)
        assert info.value.code == "line_not_found"
        assert info.value.message and info.value.hint
    with pytest.raises(SlabError) as info:
        compute_line(root, task.id, "1-1")
    assert info.value.code == "line_not_found"
    with pytest.raises(SlabError) as info:
        compute_line(root, task.id, "2-0")
    assert info.value.code == "round_not_finished"
    assert info.value.details == {"round": 2}
    with pytest.raises(SlabError) as info:
        compute_line(root, 999, "1-0")
    assert info.value.code == "task_not_found"
    with pytest.raises(SlabError) as info:
        compute_line(root, 999, "bad")
    assert info.value.code == "line_not_found"


def test_unfinished_round_error(tmp_path, monkeypatch):
    feb = make_candle_day("2025-02-10", [(540, 100, 100, 100, 100)])
    root, data_path, task, _, round_item, _ = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb)],
    )
    with pytest.raises(SlabError) as info:
        compute_line(root, task.id, "1-0")
    assert info.value.code == "round_not_finished"
    assert info.value.details == {"round": 1}
    start_round(data_path, task.id, 1, round_item.key)
    with pytest.raises(SlabError) as info:
        compute_line(root, task.id, "1-0")
    assert info.value.code == "round_not_finished"
    assert info.value.details == {"round": 1, "state": "running"}


def test_missing_corrupted_and_unsupported_round_errors(tmp_path, monkeypatch):
    root, data_path, task, folder, round_item, _ = make_task_project_for_hand(
        tmp_path, monkeypatch
    )
    regions_path, lines_path = round_paths(folder, round_item.key)
    original = lines_path.read_bytes()
    lines_path.unlink()
    with pytest.raises(SlabError) as info:
        compute_line(root, task.id, "1-0")
    assert info.value.code == "round_file_not_found"
    assert info.value.details == {"round": 1, "round_key": round_item.key}
    lines_path.write_bytes(original)
    regions_path.write_bytes(b"broken")
    with pytest.raises(SlabError) as info:
        compute_line(root, task.id, "1-0")
    assert info.value.code == "round_file_corrupted"
    assert info.value.details == {"round": 1, "round_key": round_item.key}
    regions_path.unlink()
    with pytest.raises(SlabError) as info:
        compute_line(root, task.id, "1-0")
    assert info.value.code == "round_file_not_found"
    root2, data_path2, task2, folder2, round_item2, _ = make_task_project_for_hand(
        tmp_path / "second", monkeypatch
    )
    lines2 = round_paths(folder2, round_item2.key)[1]
    rewrite_metadata(lines2, {"slab_round_format": "3"})
    with pytest.raises(SlabError) as info:
        compute_line(root2, task2.id, "1-0")
    assert info.value.code == "round_format_unsupported"
    assert info.value.details == {"round": 1, "round_key": round_item2.key}


def test_damaged_line_and_region_values_are_refused(tmp_path, monkeypatch):
    for name, query, kind in (
        (
            "null leader",
            "SELECT * REPLACE (CAST(NULL AS BIGINT) AS leader) FROM read_parquet(?)",
            "lines",
        ),
        (
            "line gap",
            "SELECT * REPLACE (CAST(line_index + 1 AS BIGINT) AS line_index) "
            "FROM read_parquet(?)",
            "lines",
        ),
        (
            "null net",
            "SELECT * REPLACE (CAST(NULL AS DOUBLE) AS net) FROM read_parquet(?)",
            "regions",
        ),
        (
            "zero drawdown",
            "SELECT * REPLACE (CAST(0.0 AS DOUBLE) AS drawdown) FROM read_parquet(?)",
            "regions",
        ),
    ):
        root, _, task, folder, round_item, _ = make_task_project_for_hand(
            tmp_path / name.replace(" ", "_"), monkeypatch
        )
        regions_path, lines_path = round_paths(folder, round_item.key)
        target = lines_path if kind == "lines" else regions_path
        rewrite_parquet(target, query, [str(target)])
        with pytest.raises(SlabError) as info:
            compute_line(root, task.id, "1-0")
        assert info.value.code == "round_file_corrupted", name
        assert info.value.details == {"round": 1, "round_key": round_item.key}
