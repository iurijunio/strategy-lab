import threading

import pytest
from job_support import make_project, make_task, result_folder
from worker_support import slow_evaluate, wait_for

from results_support import (
    CSV_COLUMNS,
    TWO_ROUNDS,
    Quiet,
    csv_view,
    expected_lines,
    minute_text,
    parse_csv,
    rewrite_parquet,
    run_small_search,
    weekday_names,
)

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.results import export_search_results, search_results
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.mining.files.round_files import (
    FORMAT_KEY,
    KIND_KEY,
    ROUND_KEY_META,
    round_paths,
)
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.storage.queue.rounds import list_rounds


def test_results_match_stored_round_files_and_pages_join_to_export(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    expected = expected_lines(project, task.id)
    assert len(expected) >= 2
    assert len({item["round"] for item in expected}) == 2
    payload = search_results(project.root, task.id, page=1, page_size=100)
    assert payload["rounds_finished"] == 2
    assert payload["rounds_total"] == 2
    assert payload["total_lines"] == len(expected)
    assert payload["lines"] == expected
    joined = []
    page = 1
    while True:
        current = search_results(project.root, task.id, page=page, page_size=1)
        if not current["lines"]:
            break
        joined.extend(current["lines"])
        page += 1
        assert page <= len(expected) + 2
    assert joined == expected
    target = tmp_path / "out.csv"
    exported = export_search_results(project.root, task.id, target)
    assert exported["lines"] == len(expected)
    assert exported["task_id"] == task.id
    assert parse_csv(target) == [csv_view(item) for item in expected]
    assert "0." in target.read_text(encoding="utf-8") or not any(
        0 < abs(item["net"]) < 1 for item in expected
    )


def test_results_filters_round_and_sweep_match_export(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    for row in list_rounds(project.data_path, task.id):
        _, lines_path = round_paths(
            project.data_path / result_folder(project, task.id), row.round_key
        )
        rewrite_parquet(
            lines_path,
            "SELECT * REPLACE ("
            f"CAST((line_index + {row.round_number}) % 2 = 0 AS BOOLEAN) AS to_scan, "
            f"CASE WHEN (line_index + {row.round_number}) % 2 = 0 THEN NULL "
            "ELSE 'best_fr_below_seed_min' END AS reason"
            ") FROM read_parquet(?)",
            [str(lines_path)],
        )
    expected = expected_lines(project, task.id)
    assert any(item["to_scan"] for item in expected)
    assert any(not item["to_scan"] for item in expected)
    for round_number in (1, 2):
        payload = search_results(project.root, task.id, round_number=round_number)
        assert payload["lines"] == [
            item for item in expected if item["round"] == round_number
        ]
        assert payload["round"] == round_number
    sweep = search_results(project.root, task.id, sweep_only=True)
    expected_sweep = [item for item in expected if item["to_scan"]]
    assert sweep["lines"] == expected_sweep
    assert sweep["sweep_only"] is True
    target = tmp_path / "sweep.csv"
    export_search_results(project.root, task.id, target, sweep_only=True)
    assert parse_csv(target) == [csv_view(item) for item in expected_sweep]
    target2 = tmp_path / "round2.csv"
    export_search_results(project.root, task.id, target2, round_number=2)
    assert parse_csv(target2) == [
        csv_view(item) for item in expected if item["round"] == 2
    ]
    assert len(expected_sweep) < len(expected)


def test_results_available_after_first_round_while_second_runs(tmp_path, monkeypatch):
    from strategy_lab.mining.search import search_round

    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = make_task(project)
    entered = threading.Event()
    release = threading.Event()
    original = search_round.evaluate_test

    def blocking(prepared, positions):
        if prepared.round_item.key.endswith("opposite_signal") and not entered.is_set():
            entered.set()
            release.wait(30)
        return original(prepared, positions)

    monkeypatch.setattr(search_round, "evaluate_test", blocking)
    answers = []
    thread = threading.Thread(
        target=lambda: answers.append(
            run_worker(project.root, stream=Quiet(), signature="sig")
        ),
        daemon=True,
    )
    thread.start()
    try:
        wait_for(
            lambda: (
                entered.is_set()
                and any(
                    r.state == "done" for r in list_rounds(project.data_path, task.id)
                )
            ),
            timeout=60,
        )
        payload = search_results(project.root, task.id)
        assert payload["rounds_finished"] == 1
        assert payload["rounds_total"] == 2
        assert payload["lines"]
        assert all(item["round"] == 1 for item in payload["lines"])
    finally:
        release.set()
        thread.join(timeout=60)
    assert answers and answers[0]["tasks"][0]["state"] == "done"
    final = search_results(project.root, task.id, page_size=100)
    assert final["rounds_finished"] == 2
    assert {item["round"] for item in final["lines"]} == {1, 2}


def test_round_filter_must_be_finished(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    with pytest.raises(SlabError) as info:
        search_results(project.root, task.id, round_number=99)
    assert info.value.code == "round_not_finished"
    assert info.value.details["round"] == 99
    with pytest.raises(SlabError) as info:
        search_results(project.root, task.id, round_number=0)
    assert info.value.code == "usage_error"
    with pytest.raises(SlabError) as info:
        search_results(project.root, task.id, page=0)
    assert info.value.code == "usage_error"
    fresh = make_project(tmp_path, candles=False, marker=False, name="fresh")
    with pytest.raises(SlabError) as info:
        search_results(fresh.root, 1)
    assert info.value.code == "task_not_found"
    assert not (fresh.data_path / "slab.db").exists()


@pytest.mark.parametrize(
    ("damage", "expected_code"),
    [
        ("missing_lines", "round_file_not_found"),
        ("missing_regions", "round_file_not_found"),
        ("bad_lines", "round_file_corrupted"),
        ("bad_regions", "round_file_corrupted"),
        ("truncated", "round_file_corrupted"),
    ],
)
def test_missing_or_damaged_round_file_names_the_round(tmp_path, damage, expected_code):
    project = make_project(tmp_path / "base", strategy=TWO_ROUNDS)
    task = run_small_search(project)
    row = list_rounds(project.data_path, task.id)[0]
    regions_path, lines_path = round_paths(
        project.data_path / result_folder(project, task.id), row.round_key
    )
    if damage == "missing_lines":
        lines_path.unlink()
    elif damage == "missing_regions":
        regions_path.unlink()
    elif damage == "bad_lines":
        lines_path.write_bytes(b"not a parquet file")
    elif damage == "bad_regions":
        regions_path.write_bytes(b"not a parquet file")
    else:
        regions_path.write_bytes(regions_path.read_bytes()[:20])
    with pytest.raises(SlabError) as info:
        search_results(project.root, task.id, round_number=1)
    assert info.value.code == expected_code
    assert info.value.details["round"] == 1
    assert row.round_key in info.value.message
    assert "Round 1" in info.value.message
    assert info.value.file


def test_results_order_by_median_fr_with_round_and_line_tie_break(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    for row in list_rounds(project.data_path, task.id):
        _, lines_path = round_paths(
            project.data_path / result_folder(project, task.id), row.round_key
        )
        rewrite_parquet(
            lines_path,
            "SELECT * REPLACE (CAST(line_index * 10 + line_index AS DOUBLE) "
            "AS median_fr) FROM read_parquet(?)",
            [str(lines_path)],
        )
    payload = search_results(project.root, task.id, page_size=1000)
    expected = expected_lines(project, task.id)
    medians = [item["median_fr"] for item in payload["lines"]]
    assert medians == sorted(medians, reverse=True)
    assert payload["lines"] == expected
    keys = [
        (-item["median_fr"], item["round"], item["median_fr"])
        for item in payload["lines"]
    ]
    assert keys == sorted(keys)


def test_results_reject_members_and_leaders_out_of_range(tmp_path):
    for index, query in enumerate(
        [
            "SELECT * REPLACE (CASE WHEN member_index = leader THEN member_index "
            "ELSE 1000000 END AS member_index) FROM read_parquet(?)",
            "SELECT * REPLACE (CASE WHEN line_index = 0 THEN 1000000 "
            "ELSE leader END AS leader) FROM read_parquet(?)",
        ]
    ):
        project = make_project(tmp_path, strategy=TWO_ROUNDS, name=f"bad-{index}")
        task = run_small_search(project)
        row = list_rounds(project.data_path, task.id)[0]
        _, lines_path = round_paths(
            project.data_path / result_folder(project, task.id), row.round_key
        )
        rewrite_parquet(lines_path, query, [str(lines_path)])
        with pytest.raises(SlabError) as info:
            search_results(project.root, task.id, round_number=1)
        assert info.value.code == "round_file_corrupted"
        assert info.value.details["round"] == 1
        assert "Round 1" in info.value.message
