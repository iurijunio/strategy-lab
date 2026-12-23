import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    delete_task,
    get_task,
    list_tasks,
    next_queued_task,
    request_task_action,
    update_task,
)

ROOT = Path(__file__).resolve().parents[2]


def test_create_and_get_task_round_trips_fields(tmp_path):
    created = create_task(
        tmp_path,
        "search",
        "alpha_strategy",
        "alpha",
        created_at="2026-12-23T10:00:00+00:00",
    )
    assert created.id == 1
    assert created.type == "search"
    assert created.strategy == "alpha_strategy"
    assert created.instrument == "alpha"
    assert created.state == "queued"
    assert created.created_at == "2026-12-23T10:00:00+00:00"
    assert created.started_at is None
    assert created.finished_at is None
    assert created.pending_request is None
    assert created.failure_code is None
    assert created.failure_message is None
    assert created.configuration is None
    assert created.code_signature is None
    assert created.holdout_cut is None
    assert created.candle_signature is None
    assert created.total_rounds is None
    assert created.result_folder is None
    assert get_task(tmp_path, created.id) == created
    assert get_task(tmp_path, 999) is None


def test_update_task_and_configuration_json_round_trip(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    configuration = {
        "search": {
            "max_tests_per_round": 100000,
            "good_region_min_fr": 2.0,
            "enabled": True,
            "tags": ["first", "second"],
            "nested": {"empty": None},
        }
    }
    updated = update_task(
        tmp_path,
        task.id,
        configuration=configuration,
        code_signature="code123",
        holdout_cut="2026-06-18T00:00:00",
        candle_signature="candles456",
        total_rounds=182,
        result_folder="results/task-1",
    )
    assert updated is not None
    assert updated.configuration == configuration
    assert get_task(tmp_path, task.id).configuration == configuration
    assert updated.code_signature == "code123"
    assert updated.holdout_cut == "2026-06-18T00:00:00"
    assert updated.candle_signature == "candles456"
    assert updated.total_rounds == 182
    assert updated.result_folder == "results/task-1"
    assert update_task(tmp_path, 999, total_rounds=1) is None


def test_ids_are_not_reused_after_delete(tmp_path):
    first = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    second = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    assert delete_task(tmp_path, second.id) is True
    third = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    assert third.id > second.id
    assert third.id != second.id
    assert delete_task(tmp_path, third.id) is True
    fourth = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    assert fourth.id > third.id
    assert fourth.id != third.id
    assert delete_task(tmp_path, first.id) is True
    assert delete_task(tmp_path, first.id) is False


def test_list_tasks_and_next_queued_task_follow_arrival_order(tmp_path):
    first = create_task(
        tmp_path,
        "search",
        "alpha_strategy",
        "alpha",
        created_at="2026-12-23T12:00:00+00:00",
    )
    second = create_task(
        tmp_path,
        "search",
        "alpha_strategy",
        "alpha",
        created_at="2026-12-23T10:00:00+00:00",
    )
    third = create_task(
        tmp_path,
        "search",
        "alpha_strategy",
        "alpha",
        created_at="2026-12-23T11:00:00+00:00",
    )
    assert next_queued_task(tmp_path) == first
    assert change_state(tmp_path, first.id, "queued", "running") is True
    assert next_queued_task(tmp_path) == second
    assert change_state(tmp_path, second.id, "queued", "paused") is True
    assert next_queued_task(tmp_path) == third
    assert [task.id for task in list_tasks(tmp_path)] == [
        first.id,
        second.id,
        third.id,
    ]
    assert change_state(tmp_path, third.id, "queued", "cancelled") is True
    assert next_queued_task(tmp_path) is None


def test_change_state_requires_expected_state_and_sets_timestamps(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha", created_at="t0")
    assert change_state(tmp_path, task.id, "running", "done", now="t1") is False
    assert get_task(tmp_path, task.id).state == "queued"
    assert change_state(tmp_path, task.id, "queued", "running", now="t1") is True
    running = get_task(tmp_path, task.id)
    assert running.state == "running"
    assert running.started_at == "t1"
    assert running.finished_at is None
    assert change_state(tmp_path, task.id, "queued", "running", now="t2") is False
    assert get_task(tmp_path, task.id).state == "running"
    assert (
        change_state(
            tmp_path,
            task.id,
            "running",
            "failed",
            failure_code="oom",
            failure_message="memory limit passed",
            now="t3",
        )
        is True
    )
    failed = get_task(tmp_path, task.id)
    assert failed.state == "failed"
    assert failed.started_at == "t1"
    assert failed.finished_at == "t3"
    assert failed.failure_code == "oom"
    assert failed.failure_message == "memory limit passed"
    assert change_state(tmp_path, task.id, "failed", "queued", now="t4") is True
    requeued = get_task(tmp_path, task.id)
    assert requeued.state == "queued"
    assert requeued.finished_at is None
    assert requeued.failure_code is None
    assert requeued.failure_message is None
    assert change_state(tmp_path, task.id, "queued", "running", now="t5") is True
    resumed = get_task(tmp_path, task.id)
    assert resumed.started_at == "t1"
    assert resumed.finished_at is None
    assert resumed.failure_code is None
    assert resumed.failure_message is None
    assert change_state(tmp_path, 999, "queued", "running") is False


def test_paused_state_has_no_finished_at(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    assert change_state(tmp_path, task.id, "queued", "running", now="t1") is True
    assert change_state(tmp_path, task.id, "running", "paused", now="t2") is True
    paused = get_task(tmp_path, task.id)
    assert paused.state == "paused"
    assert paused.started_at == "t1"
    assert paused.finished_at is None


def test_state_transition_table_refuses_disallowed_transitions(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    with pytest.raises(ValueError):
        change_state(tmp_path, task.id, "queued", "done")
    with pytest.raises(ValueError):
        change_state(tmp_path, task.id, "queued", "failed")
    with pytest.raises(ValueError):
        change_state(tmp_path, task.id, "unknown", "running")
    with pytest.raises(ValueError):
        change_state(tmp_path, task.id, "queued", "unknown")
    assert change_state(tmp_path, task.id, "queued", "running") is True
    with pytest.raises(ValueError):
        change_state(tmp_path, task.id, "running", "queued")
    assert change_state(tmp_path, task.id, "running", "paused") is True
    with pytest.raises(ValueError):
        change_state(tmp_path, task.id, "paused", "done")
    with pytest.raises(ValueError):
        change_state(tmp_path, task.id, "paused", "running")
    assert change_state(tmp_path, task.id, "paused", "queued") is True
    assert change_state(tmp_path, task.id, "queued", "running") is True
    assert change_state(tmp_path, task.id, "running", "failed") is True
    with pytest.raises(ValueError):
        change_state(tmp_path, task.id, "failed", "running")
    assert change_state(tmp_path, task.id, "failed", "queued") is True
    assert change_state(tmp_path, task.id, "queued", "cancelled") is True
    with pytest.raises(ValueError):
        change_state(tmp_path, task.id, "cancelled", "queued")
    other = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    assert change_state(tmp_path, other.id, "queued", "running") is True
    assert change_state(tmp_path, other.id, "running", "done") is True
    with pytest.raises(ValueError):
        change_state(tmp_path, other.id, "done", "queued")


def test_request_task_action_only_for_running_and_never_loses_cancel(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    assert request_task_action(tmp_path, task.id, "pause") is False
    assert request_task_action(tmp_path, task.id, "cancel") is False
    assert change_state(tmp_path, task.id, "queued", "running") is True
    assert request_task_action(tmp_path, task.id, "pause") is True
    assert get_task(tmp_path, task.id).pending_request == "pause"
    assert request_task_action(tmp_path, task.id, "cancel") is True
    assert get_task(tmp_path, task.id).pending_request == "cancel"
    assert request_task_action(tmp_path, task.id, "pause") is False
    assert get_task(tmp_path, task.id).pending_request == "cancel"
    assert change_state(tmp_path, task.id, "running", "paused") is False
    assert get_task(tmp_path, task.id).state == "running"
    assert get_task(tmp_path, task.id).pending_request == "cancel"
    assert change_state(tmp_path, task.id, "running", "done") is False
    assert get_task(tmp_path, task.id).state == "running"
    assert change_state(tmp_path, task.id, "running", "cancelled") is True
    cancelled = get_task(tmp_path, task.id)
    assert cancelled.state == "cancelled"
    assert cancelled.pending_request is None
    assert request_task_action(tmp_path, task.id, "pause") is False
    other = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    assert change_state(tmp_path, other.id, "queued", "running") is True
    assert request_task_action(tmp_path, other.id, "pause") is True
    assert change_state(tmp_path, other.id, "running", "paused") is True
    assert get_task(tmp_path, other.id).pending_request is None
    assert request_task_action(tmp_path, 999, "pause") is False
    with pytest.raises(ValueError):
        request_task_action(tmp_path, other.id, "stop")


def test_two_processes_claiming_next_queued_task_only_one_wins(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    ready_one = tmp_path / "ready1"
    ready_two = tmp_path / "ready2"
    go = tmp_path / "go"
    script = (
        "import json, pathlib, sys, time\n"
        "from strategy_lab.storage.queue.tasks import change_state, next_queued_task\n"
        "path, ready, go = map(pathlib.Path, sys.argv[1:4])\n"
        "task = next_queued_task(path)\n"
        "ready.write_text(str(task.id if task else 0))\n"
        "while not go.exists():\n"
        "    time.sleep(0.01)\n"
        "won = False\n"
        "if task is not None:\n"
        "    won = change_state(path, task.id, 'queued', 'running')\n"
        "print(json.dumps({'task': task.id if task else None, 'won': won}))\n"
    )
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(tmp_path), str(ready), str(go)],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for ready in (ready_one, ready_two)
    ]
    deadline = time.monotonic() + 30
    while not (ready_one.exists() and ready_two.exists()):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert ready_one.read_text() == str(task.id)
    assert ready_two.read_text() == str(task.id)
    go.write_text("x")
    results = []
    for process in processes:
        out, err = process.communicate(timeout=60)
        assert process.returncode == 0, err
        results.append(json.loads(out))
    assert [item["task"] for item in results] == [task.id, task.id]
    assert sum(1 for item in results if item["won"]) == 1
    assert get_task(tmp_path, task.id).state == "running"
