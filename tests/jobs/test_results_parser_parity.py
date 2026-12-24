import shutil

import pytest
from job_support import make_project, result_folder

from results_support import run_small_search, rewrite_parquet

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.results import export_search_results, search_results
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task

REGION_CASES = [
    (
        "null_start",
        'SELECT * REPLACE (CAST(NULL AS SMALLINT) AS "start") FROM read_parquet(?)',
    ),
    (
        "null_end",
        'SELECT * REPLACE (CAST(NULL AS SMALLINT) AS "end") FROM read_parquet(?)',
    ),
    (
        "null_close",
        'SELECT * REPLACE (CAST(NULL AS SMALLINT) AS "close") FROM read_parquet(?)',
    ),
    (
        "null_weekday_mask",
        "SELECT * REPLACE (CAST(NULL AS UTINYINT) AS weekday_mask) FROM read_parquet(?)",
    ),
    ("null_net", "SELECT * REPLACE (CAST(NULL AS DOUBLE) AS net) FROM read_parquet(?)"),
    (
        "null_drawdown",
        "SELECT * REPLACE (CAST(NULL AS DOUBLE) AS drawdown) FROM read_parquet(?)",
    ),
    (
        "null_weekday_trades",
        "SELECT * REPLACE (CAST(NULL AS INTEGER) AS weekday_trades_1) FROM read_parquet(?)",
    ),
    (
        "null_weekday_net",
        "SELECT * REPLACE (CAST(NULL AS DOUBLE) AS weekday_net_1) FROM read_parquet(?)",
    ),
    (
        "nan_weekday_net",
        "SELECT * REPLACE (CAST('NaN' AS DOUBLE) AS weekday_net_1) FROM read_parquet(?)",
    ),
    (
        "inf_weekday_net",
        "SELECT * REPLACE (CAST('Inf' AS DOUBLE) AS weekday_net_2) FROM read_parquet(?)",
    ),
    (
        "fr_overflow",
        "SELECT * REPLACE (CAST(1e308 AS DOUBLE) AS net, CAST(1e-300 AS DOUBLE) AS drawdown) FROM read_parquet(?)",
    ),
    (
        "net_nan",
        "SELECT * REPLACE (CAST('NaN' AS DOUBLE) AS net) FROM read_parquet(?)",
    ),
    (
        "drawdown_zero",
        "SELECT * REPLACE (CAST(0.0 AS DOUBLE) AS drawdown) FROM read_parquet(?)",
    ),
    (
        "start_after_end",
        'SELECT * REPLACE (CAST(0 AS SMALLINT) AS "end") FROM read_parquet(?)',
    ),
    (
        "end_after_close",
        'SELECT * REPLACE (CAST(1441 AS SMALLINT) AS "end") FROM read_parquet(?)',
    ),
    (
        "mask_high",
        "SELECT * REPLACE (CAST(128 AS UTINYINT) AS weekday_mask) FROM read_parquet(?)",
    ),
    (
        "weekday_trades_negative",
        "SELECT * REPLACE (CAST(-1 AS INTEGER) AS weekday_trades_1) FROM read_parquet(?)",
    ),
    (
        "position_high",
        "SELECT * REPLACE (CAST(99 AS SMALLINT) AS position_stop) FROM read_parquet(?)",
    ),
    (
        "position_negative",
        "SELECT * REPLACE (CAST(-1 AS SMALLINT) AS position_stop) FROM read_parquet(?)",
    ),
    (
        "null_position",
        "SELECT * REPLACE (CAST(NULL AS SMALLINT) AS position_stop) FROM read_parquet(?)",
    ),
]

LINE_CASES = [
    (
        "leader_not_first",
        "SELECT * FROM read_parquet(?) ORDER BY line_index, "
        "CASE WHEN member_index = leader THEN 1 ELSE 0 END",
    ),
    (
        "line_index_gap",
        "SELECT * REPLACE (CAST(line_index * 2 AS BIGINT) AS line_index) FROM read_parquet(?)",
    ),
    (
        "line_index_starts_at_one",
        "SELECT * REPLACE (CAST(line_index + 1 AS BIGINT) AS line_index) FROM read_parquet(?)",
    ),
    (
        "null_member_count",
        "SELECT * REPLACE (CAST(NULL AS BIGINT) AS member_count) FROM read_parquet(?)",
    ),
    (
        "null_median_fr",
        "SELECT * REPLACE (CAST(NULL AS DOUBLE) AS median_fr) FROM read_parquet(?)",
    ),
    (
        "null_line_index",
        "SELECT * REPLACE (CAST(NULL AS BIGINT) AS line_index) FROM read_parquet(?)",
    ),
    (
        "null_member_index",
        "SELECT * REPLACE (CAST(NULL AS BIGINT) AS member_index) FROM read_parquet(?)",
    ),
    (
        "null_leader",
        "SELECT * REPLACE (CAST(NULL AS BIGINT) AS leader) FROM read_parquet(?)",
    ),
    (
        "null_good_marker",
        "SELECT * REPLACE (CAST(NULL AS BOOLEAN) AS good_marker) FROM read_parquet(?)",
    ),
    (
        "inconsistent_fields",
        "SELECT * REPLACE (CAST(CASE WHEN line_index = 0 AND member_index != leader "
        "THEN median_fr + 1 ELSE median_fr END AS DOUBLE) AS median_fr) FROM read_parquet(?)",
    ),
    (
        "wrong_member_count",
        "SELECT * REPLACE (CAST(CASE WHEN line_index = 0 THEN member_count + 1 "
        "ELSE member_count END AS BIGINT) AS member_count) FROM read_parquet(?)",
    ),
    (
        "duplicate_member",
        "SELECT * REPLACE (CAST(CASE WHEN line_index = 0 AND member_index != leader "
        "THEN member_index + 1 ELSE member_index END AS BIGINT) AS member_index) "
        "FROM read_parquet(?)",
    ),
    (
        "leader_out_of_range",
        "SELECT * REPLACE (CAST(CASE WHEN line_index = 0 THEN 1000000 "
        "ELSE leader END AS BIGINT) AS leader) FROM read_parquet(?)",
    ),
    (
        "empty_lines",
        "SELECT * FROM read_parquet(?) WHERE false",
    ),
]

CASES = [pytest.param("regions", query, id=name) for name, query in REGION_CASES] + [
    pytest.param("lines", query, id=name) for name, query in LINE_CASES
]


@pytest.fixture(scope="module")
def base_round(tmp_path_factory):
    base = tmp_path_factory.mktemp("parity")
    project = make_project(base)
    task = run_small_search(project)
    return project.root, task.id


@pytest.mark.parametrize(("kind", "query"), CASES)
def test_results_reject_every_damaged_round_read_round_refuses(
    tmp_path, base_round, kind, query
):
    base_root, task_id = base_round
    root = shutil.copytree(base_root, tmp_path / "project")
    data_path = root / "data"
    row = list_rounds(data_path, task_id)[0]
    folder = data_path / get_task(data_path, task_id).result_folder
    regions_path, lines_path = round_paths(folder, row.round_key)
    target = regions_path if kind == "regions" else lines_path
    rewrite_parquet(target, query, [str(target)])
    with pytest.raises(SlabError) as first:
        read_round(folder, row.round_key)
    assert first.value.code == "round_file_corrupted"
    with pytest.raises(SlabError) as second:
        search_results(root, task_id, round_number=1)
    assert second.value.code == "round_file_corrupted"
    assert second.value.details["round"] == 1
    assert row.round_key in second.value.message


def test_results_and_export_wrap_null_lines_and_flipped_byte_corruption(tmp_path):
    base = tmp_path / "base"
    project = make_project(base)
    task = run_small_search(project)
    row = list_rounds(project.data_path, task.id)[0]
    folder = project.data_path / result_folder(project, task.id)
    regions_path, lines_path = round_paths(folder, row.round_key)
    lines_original = lines_path.read_bytes()
    regions_original = regions_path.read_bytes()
    rewrite_parquet(
        lines_path,
        "SELECT * REPLACE (CAST(NULL AS BIGINT) AS member_count) FROM read_parquet(?)",
        [str(lines_path)],
    )
    with pytest.raises(SlabError) as info:
        search_results(project.root, task.id, round_number=1)
    assert info.value.code == "round_file_corrupted"
    assert info.value.details["round"] == 1
    assert row.round_key in info.value.message
    target = tmp_path / "out.csv"
    with pytest.raises(SlabError) as info:
        export_search_results(project.root, task.id, target)
    assert info.value.code == "round_file_corrupted"
    assert info.value.details["round"] == 1
    assert not target.exists()
    lines_path.write_bytes(lines_original)
    for position in (0.25, 0.5, 0.75):
        damaged = bytearray(regions_original)
        index = int(len(damaged) * position)
        damaged[index] ^= 0xFF
        regions_path.write_bytes(bytes(damaged))
        with pytest.raises(SlabError) as read_error:
            read_round(folder, row.round_key)
        assert read_error.value.code == "round_file_corrupted"
        with pytest.raises(SlabError) as result_error:
            search_results(project.root, task.id, round_number=1)
        assert result_error.value.code == "round_file_corrupted"
        assert result_error.value.details["round"] == 1
        assert row.round_key in result_error.value.message
        with pytest.raises(SlabError) as export_error:
            export_search_results(project.root, task.id, target)
        assert export_error.value.code == "round_file_corrupted"
        assert export_error.value.details["round"] == 1
        assert not target.exists()
