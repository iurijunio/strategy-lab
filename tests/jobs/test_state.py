import subprocess
import sys
import time
from pathlib import Path

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.rounds import list_rounds, start_round
from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    get_task,
    list_tasks,
    request_task_action,
    update_task,
)


def make_running(data_path, state="running"):
    task = create_task(data_path, "search", "strategy", "alpha")
    if state == "running":
        assert change_state(data_path, task.id, "queued", "running")
    elif state == "paused":
        assert change_state(data_path, task.id, "queued", "running")
        assert request_task_action(data_path, task.id, "pause")
        assert change_state(data_path, task.id, "running", "paused")
    return task


def test_worker_session_recovers_crash_and_cancel(tmp_path):
    from strategy_lab.jobs.state.worker_lock import worker_session

    normal = make_running(tmp_path)
    cancelled = make_running(tmp_path)
    assert request_task_action(tmp_path, cancelled.id, "cancel")
    queued = create_task(tmp_path, "search", "strategy", "alpha")
    paused = make_running(tmp_path, state="paused")
    with worker_session(tmp_path) as recovered:
        assert sorted(recovered) == sorted([normal.id, cancelled.id])
        assert get_task(tmp_path, normal.id).state == "failed"
        assert get_task(tmp_path, normal.id).failure_code == "worker_crashed"
        assert get_task(tmp_path, normal.id).failure_message
        assert get_task(tmp_path, cancelled.id).state == "cancelled"
        assert get_task(tmp_path, cancelled.id).failure_code is None
        assert get_task(tmp_path, queued.id).state == "queued"
        assert get_task(tmp_path, paused.id).state == "paused"


def test_second_worker_is_refused_with_worker_running(tmp_path):
    from strategy_lab.jobs.state.worker_lock import worker_session

    lock = tmp_path / "worker.lock"
    with file_lock(lock):
        with pytest.raises(SlabError) as info:
            with worker_session(tmp_path):
                pass
        assert info.value.code == "worker_running"
        assert info.value.hint


def test_worker_lock_retry_waits_for_short_holder(tmp_path):
    from strategy_lab.jobs.state.worker_lock import worker_session

    lock = tmp_path / "worker.lock"
    child = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from strategy_lab.platform.file_lock import file_lock\n"
        "lock = Path(sys.argv[1])\n"
        "with file_lock(lock):\n"
        "    print('ready', flush=True)\n"
        "    time.sleep(0.25)\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", child, str(lock)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout.readline().strip() == "ready"
        with worker_session(tmp_path) as recovered:
            assert recovered == []
        assert process.wait(timeout=10) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)


def test_remove_interrupted_round_leftovers(tmp_path):
    from strategy_lab.jobs.state.worker_lock import (
        remove_interrupted_round_leftovers,
    )

    result_folder = "searches/alpha/strategy/0001_2026-12-24"
    task = create_task(
        tmp_path,
        "search",
        "strategy",
        "alpha",
        result_folder=result_folder,
    )
    folder = tmp_path / result_folder / "M1"
    folder.mkdir(parents=True)
    temp = folder / ".tmp-round-abc-part.parquet"
    temp.write_bytes(b"x")
    final = folder / "round.regions.parquet"
    final.write_bytes(b"y")
    removed = remove_interrupted_round_leftovers(tmp_path)
    assert [Path(item) for item in removed] == [temp]
    assert not temp.exists()
    assert final.read_bytes() == b"y"
    assert get_task(tmp_path, task.id).result_folder == result_folder


def test_resume_moves_failed_and_paused_to_queued(tmp_path):
    from strategy_lab.jobs.state.resume import resume_task

    failed = make_running(tmp_path)
    update_task(tmp_path, failed.id, code_signature="sig")
    assert change_state(
        tmp_path,
        failed.id,
        "running",
        "failed",
        failure_code="boom",
        failure_message="broken",
    )
    resumed = resume_task(tmp_path, failed.id, "sig")
    assert resumed.id == failed.id
    assert resumed.state == "queued"
    assert resumed.failure_code is None
    assert resumed.failure_message is None
    assert resumed.finished_at is None
    assert resumed.started_at is not None
    paused = make_running(tmp_path, state="paused")
    update_task(tmp_path, paused.id, code_signature="sig")
    again = resume_task(tmp_path, paused.id, "sig")
    assert again.state == "queued"


def test_resume_refuses_changed_code_and_wrong_states(tmp_path):
    from strategy_lab.jobs.state.resume import resume_task

    task = make_running(tmp_path)
    update_task(tmp_path, task.id, code_signature="old")
    assert change_state(
        tmp_path,
        task.id,
        "running",
        "failed",
        failure_code="boom",
        failure_message="broken",
    )
    with pytest.raises(SlabError) as info:
        resume_task(tmp_path, task.id, "new")
    assert info.value.code == "code_changed"
    assert info.value.message and info.value.hint
    assert get_task(tmp_path, task.id).state == "failed"

    with pytest.raises(SlabError) as missing:
        resume_task(tmp_path, 999, "new")
    assert missing.value.code == "task_not_found"

    running = make_running(tmp_path)
    update_task(tmp_path, running.id, code_signature="new")
    with pytest.raises(SlabError) as invalid:
        resume_task(tmp_path, running.id, "new")
    assert invalid.value.code == "task_state_invalid"
    assert get_task(tmp_path, running.id).state == "running"


def test_control_respects_pending_cancel(tmp_path):
    from strategy_lab.jobs.state.control import (
        complete_task,
        finish_failure,
        mark_cancelled,
        pause_task,
    )

    task = make_running(tmp_path)
    assert request_task_action(tmp_path, task.id, "cancel")
    assert finish_failure(tmp_path, task.id, "memory_limit", "too much") == "cancelled"
    final = get_task(tmp_path, task.id)
    assert final.state == "cancelled"
    assert final.failure_code is None
    assert final.failure_message is None

    task = make_running(tmp_path)
    assert complete_task(tmp_path, task.id) == "done"
    assert get_task(tmp_path, task.id).state == "done"

    task = make_running(tmp_path)
    assert request_task_action(tmp_path, task.id, "pause")
    assert pause_task(tmp_path, task.id) == "paused"
    assert get_task(tmp_path, task.id).state == "paused"

    task = make_running(tmp_path)
    assert mark_cancelled(tmp_path, task.id) == "cancelled"
    assert get_task(tmp_path, task.id).state == "cancelled"


@pytest.mark.parametrize("action", ["finish_failure", "complete_task", "pause_task"])
def test_cancel_race_after_read_still_reaches_cancelled(tmp_path, monkeypatch, action):
    import strategy_lab.jobs.state.control as control
    from strategy_lab.jobs.state.control import (
        complete_task,
        finish_failure,
        pause_task,
    )

    task = make_running(tmp_path)
    stale = get_task(tmp_path, task.id)
    assert request_task_action(tmp_path, task.id, "cancel")
    monkeypatch.setattr(control, "get_task", lambda data_path, task_id: stale)
    if action == "finish_failure":
        result = finish_failure(tmp_path, task.id, "memory_limit", "too much")
    elif action == "complete_task":
        result = complete_task(tmp_path, task.id)
    else:
        result = pause_task(tmp_path, task.id)
    assert result == "cancelled"
    final = get_task(tmp_path, task.id)
    assert final.state == "cancelled"
    assert final.pending_request is None
    assert final.failure_code is None
    assert final.failure_message is None


def test_recovery_cancel_race_after_list_still_reaches_cancelled(tmp_path, monkeypatch):
    import strategy_lab.jobs.state.worker_lock as worker_lock

    task = make_running(tmp_path)
    stale = list_tasks(tmp_path)[0]
    assert request_task_action(tmp_path, task.id, "cancel")
    monkeypatch.setattr(worker_lock, "list_tasks", lambda data_path: [stale])
    with worker_lock.worker_session(tmp_path) as recovered:
        assert recovered == [task.id]
    final = get_task(tmp_path, task.id)
    assert final.state == "cancelled"
    assert final.pending_request is None
    assert final.failure_code is None
    assert final.failure_message is None


@pytest.mark.parametrize("pending", [None, "pause"])
def test_failed_first_transition_without_cancel_never_cancels(
    tmp_path, monkeypatch, pending
):
    import strategy_lab.jobs.state.control as control

    task = make_running(tmp_path)
    if pending is not None:
        assert request_task_action(tmp_path, task.id, pending)
    original = control.change_state
    calls = {"count": 0}

    def first_false(*args, **kwargs):
        if calls["count"] == 0:
            calls["count"] += 1
            return False
        return original(*args, **kwargs)

    monkeypatch.setattr(control, "change_state", first_false)
    result = control.finish_failure(tmp_path, task.id, "memory_limit", "too much")
    assert result == "running"
    final = get_task(tmp_path, task.id)
    assert final.state == "running"
    assert final.pending_request == pending
    assert final.failure_code is None
    assert final.failure_message is None
