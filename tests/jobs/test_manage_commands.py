import json

import pytest
from job_support import INSTRUMENT, STRATEGY_NAME, make_project, make_task, write_json
from manage_support import error_code, sample_summary, subprocess_lock

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.control import (
    cancel_job,
    pause_job,
    resume_job,
    wait_job,
)
from strategy_lab.jobs.manage.view import list_jobs, show_job
from strategy_lab.jobs.manage import control as control_module
from strategy_lab.jobs.state.control import settle_running
from strategy_lab.storage.queue.tasks import request_task_action
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.jobs.state.worker_lock import recover_before_command
from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.rounds import (
    record_round_result,
    start_round,
    update_round_progress,
)
from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    get_task,
    update_task,
)


def request_cancel_then_settle(project, task_id):
    return settle_running(project.data_path, task_id, "cancelled")


def test_pause_cancel_change_state_or_record_pending(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    paused = pause_job(project.root, task.id)
    assert paused["state"] == "paused"
    assert paused["pending"] is False
    paused_again = error_code(pause_job, project.root, task.id)
    assert paused_again.code == "task_state_invalid"
    assert paused_again.details["state"] == "paused"
    resumed = resume_job(project.root, task.id)
    assert resumed["state"] == "queued"
    assert change_state(project.data_path, task.id, "queued", "running")
    lock_holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:
        pending = pause_job(project.root, task.id)
        assert pending["state"] == "running"
        assert pending["pending"] is True
        assert pending["pending_request"] == "pause"
        cancelled = cancel_job(project.root, task.id)
        assert cancelled["state"] == "running"
        assert cancelled["pending"] is True
        assert cancelled["pending_request"] == "cancel"
        assert get_task(project.data_path, task.id).pending_request == "cancel"
        assert request_cancel_then_settle(project, task.id) == "cancelled"
    finally:
        lock_holder.terminate()
        lock_holder.wait(timeout=10)


def test_cancel_on_paused_and_queued_is_immediate_and_terminal_refused(tmp_path):
    project = make_project(tmp_path)
    queued = make_task(project)
    result = cancel_job(project.root, queued.id)
    assert result["state"] == "cancelled"
    assert result["pending"] is False
    paused_task = make_task(project)
    pause_job(project.root, paused_task.id)
    cancelled = cancel_job(project.root, paused_task.id)
    assert cancelled["state"] == "cancelled"
    done = make_task(project)
    assert change_state(project.data_path, done.id, "queued", "running")
    assert change_state(project.data_path, done.id, "running", "done")
    for action in (pause_job, cancel_job):
        error = error_code(action, project.root, done.id)
        assert error.code == "task_state_invalid"
        assert error.details["state"] == "done"
    failed = make_task(project)
    assert change_state(project.data_path, failed.id, "queued", "running")
    assert change_state(project.data_path, failed.id, "running", "failed")
    error = error_code(pause_job, project.root, failed.id)
    assert error.code == "task_state_invalid"
    assert error.details["state"] == "failed"


def test_resume_rules_and_code_changed(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    error = error_code(resume_job, project.root, task.id)
    assert error.code == "task_state_invalid"
    assert "queued" in error.message
    assert change_state(project.data_path, task.id, "queued", "running")
    assert change_state(project.data_path, task.id, "running", "failed")
    update_task(project.data_path, task.id, code_signature="old-code")
    error = error_code(resume_job, project.root, task.id)
    assert error.code == "code_changed"
    other = make_task(project)
    assert change_state(project.data_path, other.id, "queued", "running")
    assert change_state(project.data_path, other.id, "running", "failed")
    resumed = resume_job(project.root, other.id)
    assert resumed["state"] == "queued"
    error = error_code(resume_job, project.root, 999)
    assert error.code == "task_not_found"


def test_recover_before_command_marks_crash_and_skips_live_worker(tmp_path):
    project = make_project(tmp_path)
    crashed = make_task(project)
    assert change_state(project.data_path, crashed.id, "queued", "running")
    recovered, live = recover_before_command(project.data_path)
    assert (recovered, live) == ([crashed.id], False)
    assert get_task(project.data_path, crashed.id).state == "failed"
    other = make_task(project)
    assert change_state(project.data_path, other.id, "queued", "running")
    lock_holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:
        recovered, live = recover_before_command(project.data_path)
        assert (recovered, live) == ([], True)
        assert get_task(project.data_path, other.id).state == "running"
        listed = list_jobs(project.root)
        assert [item["id"] for item in listed["tasks"]] == [crashed.id, other.id]
        other_item = listed["tasks"][1]
        assert other_item["state"] == "running"
    finally:
        lock_holder.terminate()
        lock_holder.wait(timeout=10)


def test_wait_returns_terminal_state_and_timeout(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    notices = []
    with pytest.raises(SlabError) as info:
        wait_job(project.root, task.id, timeout=0.08, on_notice=notices.append)
    assert info.value.code == "wait_timeout"
    assert notices == []
    assert "no worker" in info.value.hint.lower()
    assert "queue" in info.value.hint.lower()
    assert "slab worker" in info.value.hint
    assert get_task(project.data_path, task.id).state == "queued"
    paused_task = make_task(project)
    pause_job(project.root, paused_task.id)
    answer = wait_job(project.root, paused_task.id, timeout=1.0)
    assert answer["state"] == "paused"
    crashed = make_task(project)
    assert change_state(project.data_path, crashed.id, "queued", "running")
    answer = wait_job(project.root, crashed.id, timeout=1.0)
    assert answer["state"] == "failed"
    assert answer["failure_code"] == "worker_crashed"
    done = make_task(project)
    assert change_state(project.data_path, done.id, "queued", "running")
    assert change_state(project.data_path, done.id, "running", "done")
    answer = wait_job(project.root, done.id, timeout=1.0)
    assert answer["state"] == "done"


def test_jobs_list_and_show_report_stored_progress(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    fresh = list_jobs(project.root)
    assert fresh == {"tasks": []}
    assert not (project.data_path / "slab.db").exists()
    error = error_code(show_job, project.root, 1)
    assert error.code == "task_not_found"
    task = create_task(
        project.data_path, "search", STRATEGY_NAME, INSTRUMENT, total_rounds=2
    )
    lock_holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:
        assert change_state(project.data_path, task.id, "queued", "running")
        start_round(
            project.data_path,
            task.id,
            1,
            "M1:long:points:stop_multiple:no_signal_exit",
        )
        assert update_round_progress(
            project.data_path, task.id, 1, tests=12, find_count=3
        )
        listed = list_jobs(project.root)
        item = listed["tasks"][0]
        assert item["id"] == task.id
        assert item["state"] == "running"
        assert item["rounds_done"] == 0
        assert item["total_rounds"] == 2
        assert item["current_round"] == 1
        assert item["current_tests"] == 12
        assert item["find_count"] == 3
        shown = show_job(project.root, task.id)
        assert shown["id"] == task.id
        assert shown["current_tests"] == 12
        assert shown["rounds"][0]["round_number"] == 1
        assert shown["rounds"][0]["state"] == "running"
        assert shown["rounds"][0]["tests"] == 12
        assert shown["rounds"][0]["find_count"] == 3
        record_round_result(
            project.data_path,
            task.id,
            1,
            sample_summary(
                "M1:long:points:stop_multiple:no_signal_exit", tests=20, find_count=5
            ),
            attempt_date="2026-01-02",
        )
        changed = show_job(project.root, task.id)
        assert changed["rounds_done"] == 1
        assert changed["rounds"][0]["state"] == "done"
        assert changed["rounds"][0]["tests"] == 20
        assert changed["rounds"][0]["end_reason"] == "limit"
        assert changed["current_round"] is None
        assert changed["current_tests"] == 0
        assert list_rounds(project.data_path, task.id)[0].state == "done"
    finally:
        lock_holder.terminate()
        lock_holder.wait(timeout=10)


def test_wait_does_not_finish_on_running_with_live_worker(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    assert change_state(project.data_path, task.id, "queued", "running")
    lock_holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:
        with pytest.raises(SlabError) as info:
            wait_job(project.root, task.id, timeout=0.08)
        assert info.value.code == "wait_timeout"
        assert info.value.details["state"] == "running"
        assert get_task(project.data_path, task.id).state == "running"
    finally:
        lock_holder.terminate()
        lock_holder.wait(timeout=10)


def test_pause_running_with_pending_cancel_reports_it_without_retry(
    tmp_path, monkeypatch
):
    project = make_project(tmp_path)
    task = make_task(project)
    assert change_state(project.data_path, task.id, "queued", "running")
    assert request_task_action(project.data_path, task.id, "cancel")
    calls = []

    def fake(*args, **kwargs):
        calls.append(args)
        return False

    monkeypatch.setattr(control_module, "request_task_action", fake)
    lock_holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:
        with pytest.raises(SlabError) as info:
            pause_job(project.root, task.id)
    finally:
        lock_holder.terminate()
        lock_holder.wait(timeout=10)
    assert info.value.code == "task_state_invalid"
    assert info.value.details["state"] == "running"
    assert "cancel" in info.value.message.lower()
    assert "pending" in info.value.message.lower()
    assert calls == []
    assert get_task(project.data_path, task.id).pending_request == "cancel"
