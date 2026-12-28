import pytest

from job_support import SEARCH, write_json
from line_support import (
    feb_candle,
    hand_month,
    make_task_project as _line_task_project,
)

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.families import family_items, redo_families
from strategy_lab.storage.queue.family_joins import (
    claim_join,
    list_family_joins,
    mark_join_failed,
    mark_join_ready,
    requeue_family_joins,
)
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import (
    change_state,
    get_task,
    update_task,
)

ROUND_KEY = "M1:long:points:stop_multiple:opposite_signal"


def make_summary(round_key=ROUND_KEY):
    return {
        "round_key": round_key,
        "end_reason": "limit",
        "tests": 10,
        "discarded_tests": 0,
        "tests_with_good_region": 0,
        "good_region_count": 0,
        "stored_region_count": 0,
        "lines": 0,
        "lines_to_scan": 0,
        "elapsed_seconds": 0.0,
        "last_find_test": None,
        "regions_evaluated": 0,
        "tests_without_acceptable_region": 10,
        "sharpe_count": 0,
        "sharpe_mean": None,
        "sharpe_variance": None,
        "sharpe_best": None,
        "find_count": 0,
    }


def make_project(tmp_path, monkeypatch, name="project"):
    root, data_path, task, folder, round_item, job = _line_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb_candle())],
        sheet_data={"timeframes": ["M1", "M5"]},
        name=name,
    )
    write_json(root / "configs" / "defaults" / "search.json", SEARCH)
    return root, data_path, task, folder, round_item, job


def finish_round(data_path, task, round_item, join_timeframe=None):
    start_round(data_path, task.id, 1, round_item.key)
    record_round_result(
        data_path,
        task.id,
        1,
        make_summary(round_item.key),
        attempt_date="2025-01-10",
        join_timeframe=join_timeframe,
    )


def mark_task_done(data_path, task):
    assert change_state(data_path, task.id, "queued", "running")
    assert change_state(data_path, task.id, "running", "done")


def test_family_items_missing_waiting_queued_running_ready_failed(
    tmp_path, monkeypatch
):
    root, data_path, task, folder, round_item, job = make_project(tmp_path, monkeypatch)
    assert family_items(data_path, task) == [
        {
            "timeframe": "M1",
            "state": "missing",
            "count": None,
            "min_equal_trades": None,
            "failure_code": None,
            "failure_message": None,
        },
        {
            "timeframe": "M5",
            "state": "missing",
            "count": None,
            "min_equal_trades": None,
            "failure_code": None,
            "failure_message": None,
        },
    ]
    update_task(data_path, task.id, family_timeframes=("M1", "M5"))
    items = family_items(data_path, get_task(data_path, task.id))
    assert [item["state"] for item in items] == ["waiting", "waiting"]
    assert all(item["count"] is None for item in items)
    finish_round(data_path, task, round_item, join_timeframe="M1")
    items = family_items(data_path, get_task(data_path, task.id))
    assert [item["state"] for item in items] == ["queued", "waiting"]
    assert all(
        item["count"] is None
        and item["min_equal_trades"] is None
        and item["failure_code"] is None
        for item in items
    )
    assert claim_join(data_path, task.id, "M1") is not None
    items = family_items(data_path, get_task(data_path, task.id))
    assert items[0]["state"] == "running"
    assert mark_join_ready(
        data_path,
        task.id,
        "M1",
        line_count=4,
        family_count=2,
        min_equal_trades=0.7,
    )
    items = family_items(data_path, get_task(data_path, task.id))
    assert items[0] == {
        "timeframe": "M1",
        "state": "ready",
        "count": 2,
        "min_equal_trades": 0.7,
        "failure_code": None,
        "failure_message": None,
    }
    mark_task_done(data_path, task)
    assert (
        requeue_family_joins(
            data_path,
            task.id,
            ["M5"],
            min_equal_trades=0.6,
        )
        == "queued"
    )
    assert claim_join(data_path, task.id, "M5") is not None
    assert mark_join_failed(
        data_path,
        task.id,
        "M5",
        "recompute_mismatch",
        "numbers differ",
    )
    items = family_items(data_path, get_task(data_path, task.id))
    assert items[1] == {
        "timeframe": "M5",
        "state": "failed",
        "count": None,
        "min_equal_trades": None,
        "failure_code": "recompute_mismatch",
        "failure_message": "numbers differ",
    }


def test_redo_refuses_queued_and_running_task(tmp_path, monkeypatch):
    from manage_support import subprocess_lock

    root, data_path, task, folder, round_item, job = make_project(tmp_path, monkeypatch)
    finish_round(data_path, task, round_item)
    with pytest.raises(SlabError) as queued:
        redo_families(root, task.id)
    assert queued.value.code == "task_state_invalid"
    assert change_state(data_path, task.id, "queued", "running")
    holder = subprocess_lock(tmp_path, data_path / "worker.lock")
    try:
        with pytest.raises(SlabError) as running:
            redo_families(root, task.id)
        assert running.value.code == "task_state_invalid"
    finally:
        holder.terminate()
        holder.wait(timeout=10)


def test_redo_requires_finished_timeframe(tmp_path, monkeypatch):
    root, data_path, task, folder, round_item, job = make_project(tmp_path, monkeypatch)
    mark_task_done(data_path, task)
    with pytest.raises(SlabError) as info:
        redo_families(root, task.id)
    assert info.value.code == "task_state_invalid"
    assert "timeframe" in info.value.message


def test_redo_old_search_uses_current_limit_and_hides_old_families(
    tmp_path, monkeypatch
):
    root, data_path, task, folder, round_item, job = make_project(tmp_path, monkeypatch)
    finish_round(data_path, task, round_item)
    mark_task_done(data_path, task)
    old_file = folder / "M1.families.json"
    old_file.write_text('{"old": true}\n', encoding="utf-8")
    write_json(root / "configs" / "search.json", {"family_min_equal_trades": 0.85})
    result = redo_families(root, task.id)
    assert result["id"] == task.id
    assert [(item["timeframe"], item["state"]) for item in result["families"]] == [
        ("M1", "queued"),
        ("M5", "missing"),
    ]
    assert result["families"][0]["count"] is None
    assert result["families"][0]["min_equal_trades"] is None
    assert old_file.read_text(encoding="utf-8") == '{"old": true}\n'
    rows = list_family_joins(data_path, task.id)
    assert len(rows) == 1
    assert rows[0].timeframe == "M1"
    assert rows[0].state == "queued"
    assert rows[0].min_equal_trades == 0.85
    assert rows[0].line_count is None and rows[0].family_count is None
    with pytest.raises(SlabError) as again:
        redo_families(root, task.id)
    assert again.value.code == "task_state_invalid"
    assert claim_join(data_path, task.id, "M1") is not None
    from manage_support import subprocess_lock

    holder = subprocess_lock(tmp_path, data_path / "worker.lock")
    try:
        with pytest.raises(SlabError) as running:
            redo_families(root, task.id)
        assert running.value.code == "task_state_invalid"
    finally:
        holder.terminate()
        holder.wait(timeout=10)
    assert mark_join_ready(
        data_path,
        task.id,
        "M1",
        line_count=4,
        family_count=2,
        min_equal_trades=0.85,
    )
    write_json(root / "configs" / "search.json", {"family_min_equal_trades": 0.9})
    again_result = redo_families(root, task.id)
    assert again_result["families"][0]["state"] == "queued"
    assert list_family_joins(data_path, task.id)[0].min_equal_trades == 0.9
