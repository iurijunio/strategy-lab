from watcher_support import (
    FakeClock,
    FakeOpener,
    add_task,
    alive_factory,
    fail_last,
    make_project_and_task,
    make_watcher,
)

from strategy_lab.api import queue_watcher as watcher_module
from strategy_lab.errors import SlabError


def test_run_false_never_opens_worker_and_creates_no_lock(tmp_path):
    project = make_project_and_task(tmp_path, requested=False)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    assert opener.calls == []
    assert watcher.state() == {
        "state": "stopped",
        "started_at": None,
        "last_error": None,
    }
    assert not (project.data_path / "worker.lock").exists()


def test_three_clean_exit_failures_stop_with_reason(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    assert len(opener.calls) == 1
    assert watcher.state()["state"] == "starting"
    for streak in (1, 2, 3):
        fail_last(opener, watcher)
        state = watcher.state()
        assert state["state"] == "stopped"
        assert state["started_at"] is None
        assert state["last_error"]["code"] == "worker_start_failed"
        assert "ended" in state["last_error"]["message"]
        if streak < 3:
            watcher.check()
            assert len(opener.calls) == streak + 1
            assert watcher.state()["state"] == "starting"
    watcher.check()
    assert len(opener.calls) == 3
    assert watcher.state()["last_error"]["code"] == "worker_start_failed"


def test_new_request_restarts_failure_count_after_stop(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    for _ in range(3):
        fail_last(opener, watcher)
        watcher.check()
    assert len(opener.calls) == 3
    assert watcher.state()["last_error"] is not None
    add_task(project, requested=True)
    watcher.check()
    assert len(opener.calls) == 4
    state = watcher.state()
    assert state["state"] == "starting"
    assert state["last_error"] is None


def test_new_request_during_failures_restarts_count(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    fail_last(opener, watcher)
    watcher.check()
    fail_last(opener, watcher)
    assert len(opener.calls) == 2
    assert watcher.state()["last_error"] is not None
    add_task(project, requested=True)
    watcher.check()
    assert len(opener.calls) == 3
    assert watcher.state()["last_error"] is None
    for _ in range(2):
        fail_last(opener, watcher)
        watcher.check()
    assert len(opener.calls) == 5
    fail_last(opener, watcher)
    watcher.check()
    assert len(opener.calls) == 5
    assert watcher.state()["last_error"]["code"] == "worker_start_failed"


def test_database_error_does_not_kill_watcher_and_retries(tmp_path, monkeypatch):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    original = watcher_module.list_task_refs

    def broken(data_path):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(watcher_module, "list_task_refs", broken)
    watcher.check()
    assert opener.calls == []
    state = watcher.state()
    assert state["state"] == "stopped"
    assert state["last_error"]["code"] == "internal_error"
    monkeypatch.setattr(watcher_module, "list_task_refs", original)
    watcher.check()
    assert len(opener.calls) == 1
    state = watcher.state()
    assert state["state"] == "starting"
    assert state["last_error"] is None


def test_opener_error_sets_worker_start_failed_and_stops_after_three(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    attempts = []

    def failing_opener(root):
        attempts.append(root)
        raise SlabError(
            "worker_start_failed",
            "Could not start the worker process: boom.",
            "Check the environment.",
        )

    watcher = make_watcher(project, failing_opener, clock)
    for _ in range(4):
        watcher.check()
        state = watcher.state()
        assert state["state"] == "stopped"
        assert state["last_error"]["code"] == "worker_start_failed"
    assert len(attempts) == 3


def test_restart_resets_streak(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    for _ in range(3):
        fail_last(opener, watcher)
        watcher.check()
    assert len(opener.calls) == 3
    watcher.check(restart=True)
    assert len(opener.calls) == 4
    assert watcher.state()["last_error"] is None
