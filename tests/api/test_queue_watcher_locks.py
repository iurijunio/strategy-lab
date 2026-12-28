import pytest

from watcher_support import (
    FakeClock,
    FakeOpener,
    FakeWorker,
    add_task,
    alive_factory,
    make_project_and_task,
    make_watcher,
)

from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.tasks import change_state, delete_task, get_task


def test_worker_timeout_stops_and_counts_failure(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    worker = opener.workers[0]
    assert watcher.state()["state"] == "starting"
    clock.advance(59.0)
    watcher.check()
    assert worker.stopped is False
    assert watcher.state()["state"] == "starting"
    clock.advance(2.0)
    watcher.check()
    assert worker.stopped is False
    assert watcher.state()["state"] == "starting"
    clock.advance(2.0)
    watcher.check()
    assert worker.stopped is True
    state = watcher.state()
    assert state["state"] == "stopped"
    assert state["last_error"]["code"] == "worker_start_failed"
    assert "60" in state["last_error"]["message"]
    assert len(opener.calls) == 1
    watcher.check()
    assert len(opener.calls) == 2
    assert watcher.state()["state"] == "starting"


def test_brief_foreign_lock_at_timeout_only_delays_stop(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    worker = opener.workers[0]
    clock.advance(60.0)
    with file_lock(project.data_path / "worker.lock"):
        state = watcher.check_and_state()
    assert worker.stopped is False
    assert state["state"] == "starting"
    assert state["started_at"] is None
    assert state["last_error"] is None
    watcher.check()
    assert worker.stopped is False
    clock.advance(2.0)
    watcher.check()
    assert worker.stopped is True
    state = watcher.state()
    assert state["state"] == "stopped"
    assert state["last_error"]["code"] == "worker_start_failed"


def test_brief_lock_held_by_others_delays_opening(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    with file_lock(project.data_path / "worker.lock"):
        watcher.check()
        state = watcher.state()
    assert opener.calls == []
    assert state["state"] == "running"
    assert state["started_at"] is None
    assert state["last_error"] is None
    watcher.check()
    assert len(opener.calls) == 1
    state = watcher.state()
    assert state["state"] == "starting"
    assert state["started_at"] is None


def test_two_brief_foreign_locks_do_not_confirm_own_worker(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    worker = opener.workers[0]
    lock_path = project.data_path / "worker.lock"
    with file_lock(lock_path):
        watcher.check()
        state = watcher.state()
    assert state["state"] == "starting"
    assert state["started_at"] is None
    clock.advance(1.2)
    with file_lock(lock_path):
        watcher.check()
        state = watcher.state()
    assert state["state"] == "starting"
    assert state["started_at"] is None
    watcher.check()
    assert worker.stopped is False
    assert watcher.state()["state"] == "starting"
    clock.advance(59.0)
    watcher.check()
    assert worker.stopped is False
    assert watcher.state()["state"] == "starting"
    clock.advance(2.0)
    watcher.check()
    assert worker.stopped is True
    state = watcher.state()
    assert state["state"] == "stopped"
    assert state["last_error"]["code"] == "worker_start_failed"


def test_own_worker_confirmed_only_by_task_reaching_worker_state(tmp_path):
    project = make_project_and_task(tmp_path)
    task = get_task(project.data_path, 1)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    with file_lock(project.data_path / "worker.lock"):
        state = watcher.check_and_state()
    assert state["state"] == "starting"
    assert state["started_at"] is None
    assert change_state(project.data_path, task.id, "queued", "running")
    state = watcher.check_and_state()
    assert state["state"] == "running"
    assert state["started_at"] is not None
    assert state["last_error"] is None


@pytest.mark.parametrize("target", ["paused", "cancelled"])
def test_user_stop_state_does_not_confirm_and_timeout_fails_with_waiting_request(
    tmp_path, target
):
    project = make_project_and_task(tmp_path)
    first = get_task(project.data_path, 1)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    worker = opener.workers[0]
    assert change_state(project.data_path, first.id, "queued", target)
    watcher.check()
    state = watcher.state()
    assert state["state"] == "starting"
    assert state["started_at"] is None
    add_task(project, requested=True)
    clock.advance(60.0)
    watcher.check()
    assert worker.stopped is False
    state = watcher.state()
    assert state["state"] == "starting"
    clock.advance(2.0)
    watcher.check()
    assert worker.stopped is True
    state = watcher.state()
    assert state["state"] == "stopped"
    assert state["last_error"]["code"] == "worker_start_failed"
    watcher.check()
    assert len(opener.calls) == 2


@pytest.mark.parametrize("target", ["paused", "cancelled", "deleted"])
def test_user_removed_queued_task_clean_exit_is_not_error(tmp_path, target):
    project = make_project_and_task(tmp_path)
    task = get_task(project.data_path, 1)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    worker = opener.workers[0]
    if target == "deleted":
        assert delete_task(project.data_path, task.id)
    else:
        assert change_state(project.data_path, task.id, "queued", target)
    watcher.check()
    state = watcher.state()
    assert state["state"] == "starting"
    assert state["started_at"] is None
    worker.alive = False
    watcher.check()
    state = watcher.state()
    assert state["state"] == "stopped"
    assert state["started_at"] is None
    assert state["last_error"] is None
    watcher.check()
    assert len(opener.calls) == 1


def test_exit_with_worker_running_is_not_error(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    opener.workers[-1].alive = False
    with file_lock(project.data_path / "worker.lock"):
        watcher.check()
        state = watcher.state()
    assert len(opener.calls) == 1
    assert state["state"] == "running"
    assert state["started_at"] is None
    assert state["last_error"] is None
    watcher.check()
    assert len(opener.calls) == 2
    state = watcher.state()
    assert state["state"] == "starting"
    assert state["last_error"] is None


def test_exit_result_worker_running_is_not_error(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(
        lambda index, root: FakeWorker(
            alive=True,
            result={"code": "worker_running", "message": "Another worker is running."},
        )
    )
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    opener.workers[-1].alive = False
    watcher.check()
    state = watcher.state()
    assert state["last_error"] is None
    assert len(opener.calls) == 2
