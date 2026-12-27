import pytest

from family_support import (
    hand_month,
    line_settings_for,
    make_candle_day,
    make_task_project,
    make_task_project_for_hand,
    stored_row,
    write_line_round,
)

from strategy_lab.errors import SlabError
from strategy_lab.mining.families.build import build_families
from strategy_lab.mining.families.family_file import (
    FAMILY_FORMAT_VERSION,
    family_file_path,
    read_family_file,
)
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import get_task, update_task

SUMMARY = {
    "end_reason": "limit",
    "tests": 1,
    "discarded_tests": 0,
    "tests_with_good_region": 1,
    "good_region_count": 1,
    "stored_region_count": 1,
    "lines": 1,
    "lines_to_scan": 1,
    "elapsed_seconds": 0.0,
    "last_find_test": None,
    "find_count": 0,
    "regions_evaluated": 1,
    "tests_without_acceptable_region": 0,
    "sharpe_count": 0,
    "sharpe_mean": None,
    "sharpe_variance": None,
    "sharpe_best": None,
}

def hand_document():
    return {
        "schema_version": FAMILY_FORMAT_VERSION,
        "timeframe": "M1",
        "min_equal_trades": 0.7,
        "line_count": 1,
        "families": [
            {
                "id": "M1-0",
                "timeframe": "M1",
                "rounds": [1],
                "directions": ["long"],
                "stop_types": ["points"],
                "target_types": ["stop_multiple"],
                "exit_modes": ["no_signal_exit"],
                "lines": 1,
                "best_fr": 0.5,
                "median_fr": 0.5,
                "ranges_to_test": {
                    "parameters": {"level": {"min": 100, "max": 100}},
                    "stop": {"points": {"min": 2, "max": 2}},
                    "target": {"min": 1.0, "max": 1.0},
                },
                "windows": [{"start": "09:00", "end": "09:30", "close": "09:30"}],
                "weekday_groups": [["mon"]],
                "cover_line_id": "1-0",
                "line_ids": ["1-0"],
            }
        ],
    }

def test_build_families_writes_hand_expected_document(tmp_path, monkeypatch):
    root, data_path, task, folder, round_item, job = make_task_project_for_hand(
        tmp_path, monkeypatch
    )
    summary = build_families(
        data_path,
        task.id,
        "M1",
        min_equal_trades=0.7,
        cores=1,
    )
    path = family_file_path(folder, "M1")
    assert summary == {
        "timeframe": "M1",
        "lines": 1,
        "families": 1,
        "file": str(path),
    }
    assert read_family_file(folder, "M1") == hand_document()
    assert path.read_bytes().endswith(b"\n")

def test_old_pinned_configuration_without_family_limit_still_builds(
    tmp_path, monkeypatch
):
    root, data_path, task, folder, round_item, job = make_task_project_for_hand(
        tmp_path, monkeypatch
    )
    old = get_task(data_path, task.id).configuration
    old["search"] = {
        key: value
        for key, value in old["search"].items()
        if key != "family_min_equal_trades"
    }
    update_task(data_path, task.id, configuration=old)
    build_families(data_path, task.id, "M1", min_equal_trades=0.7, cores=1)
    assert read_family_file(folder, "M1") == hand_document()
    assert (
        "family_min_equal_trades"
        not in get_task(data_path, task.id).configuration["search"]
    )

def test_recompute_mismatch_stops_join_and_keeps_older_file(tmp_path, monkeypatch):
    feb = make_candle_day("2025-02-10", [(540, 100, 100, 100, 100)])
    root, data_path, task, folder, round_item, job = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb)],
    )
    start_round(data_path, task.id, 1, round_item.key)
    summary = {"round_key": round_item.key, **SUMMARY}
    record_round_result(data_path, task.id, 1, summary, attempt_date="2025-01-10")
    write_line_round(
        folder,
        round_item,
        (1,),
        [
            stored_row(
                trades=2,
                net=1.0,
                drawdown=2.0,
                fr=0.5,
                weekday_trades=[2],
            )
        ],
        line_settings_for(job),
    )
    path = family_file_path(folder, "M1")
    path.write_text("older\n", encoding="utf-8")
    with pytest.raises(SlabError) as info:
        build_families(data_path, task.id, "M1", min_equal_trades=0.7, cores=1)
    assert info.value.code == "recompute_mismatch"
    assert info.value.details["line"] == "1-0"
    assert path.read_text(encoding="utf-8") == "older\n"
    assert not any(item.name.startswith(".tmp-family-") for item in folder.iterdir())

def test_stop_check_stops_between_steps_and_keeps_older_file(tmp_path, monkeypatch):
    root, data_path, task, folder, round_item, job = make_task_project_for_hand(
        tmp_path, monkeypatch
    )
    path = family_file_path(folder, "M1")
    path.write_text("older\n", encoding="utf-8")
    calls = []

    def stop_check():
        calls.append(1)
        if len(calls) == 2:
            raise SlabError("memory_limit", "stopped", "free memory")

    with pytest.raises(SlabError) as info:
        build_families(
            data_path,
            task.id,
            "M1",
            min_equal_trades=0.7,
            cores=1,
            stop_check=stop_check,
        )
    assert info.value.code == "memory_limit"
    assert calls
    assert path.read_text(encoding="utf-8") == "older\n"

def test_families_identical_with_one_and_four_cores(tmp_path, monkeypatch):
    feb = make_candle_day("2025-02-10", [(540, 100, 100, 100, 100)])
    root, data_path, task, folder, round_item, job = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb)],
        strategy_data={"exit_modes": ["no_signal_exit", "opposite_signal"]},
    )
    assert len(job.plan.rounds) == 2
    row = stored_row(trades=3, net=1.0, drawdown=2.0, fr=0.5, weekday_trades=[3])
    for number, item in enumerate(job.plan.rounds, start=1):
        start_round(data_path, task.id, number, item.key)
        summary = {"round_key": item.key, **SUMMARY}
        record_round_result(
            data_path, task.id, number, summary, attempt_date="2025-01-10"
        )
        write_line_round(
            folder,
            item,
            (1,),
            [row],
            line_settings_for(job),
        )
    first = build_families(data_path, task.id, "M1", min_equal_trades=0.7, cores=1)
    data_one = family_file_path(folder, "M1").read_bytes()
    second = build_families(data_path, task.id, "M1", min_equal_trades=0.7, cores=4)
    data_four = family_file_path(folder, "M1").read_bytes()
    assert first == second
    assert data_one == data_four
    document = read_family_file(folder, "M1")
    assert document["line_count"] == 2
    assert document["families"][0]["line_ids"] == ["1-0", "2-0"]
    assert document["families"][0]["exit_modes"] == [
        "opposite_signal",
        "no_signal_exit",
    ]

def test_family_join_ignores_unmarked_lines(tmp_path, monkeypatch):
    feb = make_candle_day("2025-02-10", [(540, 100, 100, 100, 100)])
    root, data_path, task, folder, round_item, job = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb)],
        search_data={"seed_min_fr": 1.0},
    )
    start_round(data_path, task.id, 1, round_item.key)
    summary = {"round_key": round_item.key, **SUMMARY}
    record_round_result(data_path, task.id, 1, summary, attempt_date="2025-01-10")
    write_line_round(
        folder,
        round_item,
        (1,),
        [stored_row(trades=3, net=1.0, drawdown=2.0, fr=0.5, weekday_trades=[3])],
        line_settings_for(job),
    )
    summary_result = build_families(
        data_path, task.id, "M1", min_equal_trades=0.7, cores=1
    )
    assert summary_result["lines"] == 0
    assert summary_result["families"] == 0
    document = read_family_file(folder, "M1")
    assert document["line_count"] == 0
    assert document["families"] == []

def test_unknown_timeframe_has_usage_error(tmp_path, monkeypatch):
    root, data_path, task, folder, round_item, job = make_task_project_for_hand(
        tmp_path, monkeypatch
    )
    with pytest.raises(SlabError) as info:
        build_families(data_path, task.id, "M5", min_equal_trades=0.7, cores=1)
    assert info.value.code == "usage_error"
