import subprocess

from queue_support import make_project, wait_until
from watcher_support import (
    FakeClock,
    FakeOpener,
    add_task,
    alive_factory,
    make_project_and_task,
    make_watcher,
)
from worker_support import closing_paths, start_child, stop_child, wait_flight

from strategy_lab.api.queue_watcher import QueueWatcher
from strategy_lab.jobs.state.worker_lock import worker_lock_held
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.tasks import (
    get_task,
    request_task_action,
)


class ChildHandle:
    def __init__(self, process):
        self.process = process
        self.pid = process.pid

    def is_alive(self):
        return self.process.poll() is None

    def exit_result(self):
        code = self.process.poll()
        if code in (None, 0):
            return None
        return {
            "code": "internal_error",
            "message": f"Worker process exited with code {code}.",
        }

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()
        try:
            self.process.communicate(timeout=10)
        except (subprocess.TimeoutExpired, ValueError):
            pass


def test_free_lock_at_60s_stops_only_after_two_seconds_free(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    worker = opener.workers[0]
    clock.advance(60.0)
    watcher.check()
    assert worker.stopped is False
    state = watcher.state()
    assert state["state"] == "starting"
    assert state["last_error"] is None
    clock.advance(1.9)
    watcher.check()
    assert worker.stopped is False
    clock.advance(0.1)
    watcher.check()
    assert worker.stopped is True
    state = watcher.state()
    assert state["state"] == "stopped"
    assert state["last_error"]["code"] == "worker_start_failed"


def test_free_held_free_restarts_free_observation(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    worker = opener.workers[0]
    lock_path = project.data_path / "worker.lock"
    clock.advance(60.0)
    watcher.check()
    assert worker.stopped is False
    clock.advance(1.0)
    with file_lock(lock_path):
        watcher.check()
    assert worker.stopped is False
    clock.advance(0.5)
    watcher.check()
    assert worker.stopped is False
    clock.advance(1.9)
    watcher.check()
    assert worker.stopped is False
    assert watcher.state()["state"] == "starting"
    clock.advance(0.1)
    watcher.check()
    assert worker.stopped is True
    state = watcher.state()
    assert state["state"] == "stopped"
    assert state["last_error"]["code"] == "worker_start_failed"


def test_two_free_checks_ten_ms_apart_do_not_stop_at_timeout(tmp_path):
    project = make_project_and_task(tmp_path)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    worker = opener.workers[0]
    clock.advance(60.0)
    watcher.check()
    assert worker.stopped is False
    clock.advance(0.01)
    watcher.check()
    assert worker.stopped is False
    assert watcher.state()["state"] == "starting"
    clock.advance(1.99)
    watcher.check()
    assert worker.stopped is True
    state = watcher.state()
    assert state["state"] == "stopped"
    assert state["last_error"]["code"] == "worker_start_failed"


def test_free_lock_gap_between_passes_does_not_kill_real_worker(tmp_path):
    project = make_project(tmp_path, name="gate_gap")
    first = add_task(project, requested=True)
    clock = FakeClock()
    opened = []
    paths = closing_paths(project.root)

    def opener(root):
        handle = ChildHandle(
            start_child(
                tmp_path,
                "gap_gate_worker",
                root,
                "sig",
                closing_gate="after",
            )
        )
        opened.append(handle)
        return handle

    watcher = QueueWatcher(project.root, opener=opener, clock=clock)
    try:
        with file_lock(project.data_path / "import.lock"):
            watcher.check()
            assert len(opened) == 1
            wait_until(
                lambda: get_task(project.data_path, first.id).state == "running",
                timeout=90,
            )
            second = add_task(project, requested=True)
            assert request_task_action(project.data_path, first.id, "pause")
            wait_until(
                lambda: get_task(project.data_path, first.id).state == "paused",
                timeout=90,
            )
            wait_until(
                lambda: get_task(project.data_path, second.id).state == "running",
                timeout=90,
            )
        wait_until(
            lambda: get_task(project.data_path, second.id).state == "done",
            timeout=180,
        )
        wait_flight(opened[0].process, paths["after"], timeout=180)
        wait_until(lambda: not worker_lock_held(project.data_path), timeout=30)
        extra = add_task(project, requested=True)
        clock.advance(61.0)
        watcher.check()
        assert opened[0].process.poll() is None
        state = watcher.state()
        assert state["state"] == "starting"
        assert state["started_at"] is None
        assert state["last_error"] is None
        paths["release"].write_text("go", encoding="utf-8")
        out, err = opened[0].process.communicate(timeout=180)
        assert opened[0].process.returncode == 0, (out, err)
        wait_until(
            lambda: get_task(project.data_path, extra.id).state == "done",
            timeout=180,
        )
        watcher.check()
        state = watcher.state()
        assert state["state"] == "stopped"
        assert state["last_error"] is None
    finally:
        if opened:
            if not paths["release"].exists():
                paths["release"].write_text("go", encoding="utf-8")
            stop_child(opened[0].process)
