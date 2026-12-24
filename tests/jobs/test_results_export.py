import csv

import pytest
from job_support import make_project

from results_support import (
    CSV_COLUMNS,
    TWO_ROUNDS,
    minute_text,
    parse_csv,
    rewrite_parquet,
    run_small_search,
)

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.results import export_search_results, search_results
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task


def test_results_read_every_change_from_stored_data(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    before = search_results(project.root, task.id)["lines"]
    row = list_rounds(project.data_path, task.id)[0]
    regions_path, lines_path = round_paths(
        project.data_path / get_task(project.data_path, task.id).result_folder,
        row.round_key,
    )
    rewrite_parquet(
        lines_path,
        "SELECT * REPLACE (CAST(median_fr + 100 AS DOUBLE) AS median_fr, "
        "CAST(best_fr + 50 AS DOUBLE) AS best_fr) FROM read_parquet(?)",
        [str(lines_path)],
    )
    rewrite_parquet(
        regions_path,
        "SELECT * REPLACE (CAST(net + 11.5 AS DOUBLE) AS net, "
        "CAST(drawdown + 2.25 AS DOUBLE) AS drawdown, "
        "CAST(start + 1 AS SMALLINT) AS start) FROM read_parquet(?)",
        [str(regions_path)],
    )
    after = search_results(project.root, task.id, round_number=1)["lines"]
    original = [item for item in before if item["round"] == 1]
    after_sorted = sorted(after, key=lambda item: (item["median_fr"], item["net"]))
    before_sorted = sorted(
        original, key=lambda item: (item["median_fr"] + 100, item["net"] + 11.5)
    )
    assert len(after_sorted) == len(before_sorted)
    for left, right in zip(after_sorted, before_sorted):
        assert left["median_fr"] == right["median_fr"] + 100
        assert left["best_fr"] == right["best_fr"] + 50
        assert left["net"] == right["net"] + 11.5
        assert left["drawdown"] == right["drawdown"] + 2.25
        assert left["window"]["start"] == minute_text(
            int(right["window"]["start"][:2]) * 60
            + int(right["window"]["start"][3:])
            + 1
        )


def test_export_refuses_existing_file_and_streams_safely(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    target = tmp_path / "list.csv"
    target.write_text("old", encoding="utf-8")
    with pytest.raises(SlabError) as info:
        export_search_results(project.root, task.id, target)
    assert info.value.code == "export_file_exists"
    assert target.read_text(encoding="utf-8") == "old"
    answer = export_search_results(project.root, task.id, target, replace=True)
    assert answer["replaced"] is True
    assert target.read_text(encoding="utf-8") != "old"
    assert list(tmp_path.glob("*.tmp*")) == []
    row = list_rounds(project.data_path, task.id)[0]
    _, lines_path = round_paths(
        project.data_path / get_task(project.data_path, task.id).result_folder,
        row.round_key,
    )
    lines_path.unlink()
    failed_target = tmp_path / "failed.csv"
    before = target.read_bytes()
    with pytest.raises(SlabError) as info:
        export_search_results(project.root, task.id, failed_target)
    assert info.value.code == "round_file_not_found"
    assert not failed_target.exists()
    assert list(tmp_path.glob("*.tmp*")) == []
    with pytest.raises(SlabError) as info:
        export_search_results(project.root, task.id, failed_target, replace=True)
    assert info.value.code == "round_file_not_found"
    assert not failed_target.exists()
    assert target.read_bytes() == before


def test_export_keeps_full_float_precision(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    row = list_rounds(project.data_path, task.id)[0]
    regions_path, lines_path = round_paths(
        project.data_path / get_task(project.data_path, task.id).result_folder,
        row.round_key,
    )
    rewrite_parquet(
        lines_path,
        "SELECT * REPLACE (CAST(123.45678901234567 AS DOUBLE) AS median_fr, "
        "CAST(12.345678901234567 AS DOUBLE) AS best_fr) FROM read_parquet(?)",
        [str(lines_path)],
    )
    rewrite_parquet(
        regions_path,
        "SELECT * REPLACE (CAST(1.2345678901234567 AS DOUBLE) AS net, "
        "CAST(0.7 AS DOUBLE) AS drawdown) FROM read_parquet(?)",
        [str(regions_path)],
    )
    target = tmp_path / "precision.csv"
    export_search_results(project.root, task.id, target)
    with open(target, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [item["round"] for item in rows]
    round_one = [item for item in rows if item["round"] == "1"]
    assert round_one
    assert all(item["median_fr"] == repr(123.45678901234567) for item in round_one)
    assert all(item["best_fr"] == repr(12.345678901234567) for item in round_one)
    assert all(item["net"] == repr(1.2345678901234567) for item in round_one)
    assert all(item["drawdown"] == repr(0.7) for item in round_one)
