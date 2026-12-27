import subprocess
import threading

import httpx
import pytest

from queue_support import (
    INSTRUMENT,
    JSON_HEADERS,
    STRATEGY_NAME,
    api_server,
    client_for,
    make_api_project,
    make_project,
    read_events,
    stop_recorded_pids,
    wait_until,
)
from worker_support import (
    closing_paths,
    start_child,
    stop_child,
    wait_flight,
)

from strategy_lab.api.queue_watcher import QueueWatcher
from strategy_lab.jobs.state.worker_lock import worker_lock_held
from strategy_lab.jobs.state.worker_process import start_worker
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.tasks import create_task, get_task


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


def add_requested(project):
    return create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        run_requested=True,
    )


@pytest.mark.parametrize("gate", ["before", "after"])
def test_request_stored_while_worker_holds_closing_gate_runs(tmp_path, gate):
    project = make_project(tmp_path, name=f"gate_{gate}")
    first = add_requested(project)
    paths = closing_paths(project.root)
    opened = []

    def opener(root):
        handle = ChildHandle(
            start_child(
                tmp_path,
                f"gated_{gate}",
                root,
                "sig",
                closing_gate=gate,
            )
        )
        opened.append(handle)
        return handle

    watcher = QueueWatcher(project.root, opener=opener)
    try:
        watcher.check()
        assert len(opened) == 1
        wait_flight(opened[0].process, paths[gate])
        assert get_task(project.data_path, first.id).state == "done"
        second = add_requested(project)
        watcher.check()
        assert len(opened) == 1
        paths["release"].write_text("go", encoding="utf-8")
        out, err = opened[0].process.communicate(timeout=180)
        assert opened[0].process.returncode == 0, (out, err)
        watcher.check()
        assert get_task(project.data_path, second.id).state == "done"
        state = watcher.state()
        assert state["state"] == "stopped"
        assert state["last_error"] is None
    finally:
        for handle in opened:
            stop_child(handle.process)


def test_two_simultaneous_http_requests_open_one_worker(tmp_path):
    project, base_url = make_api_project(tmp_path, name="simultaneous")
    log = tmp_path / "opens.jsonl"
    barrier = threading.Barrier(2)
    responses = []
    errors = []

    def send():
        try:
            barrier.wait(timeout=10)
            response = httpx.post(
                f"{base_url}/api/v1/searches",
                json={
                    "strategy": STRATEGY_NAME,
                    "instrument": INSTRUMENT,
                    "run": True,
                },
                headers=JSON_HEADERS,
                timeout=30.0,
                trust_env=False,
            )
            responses.append(response)
        except Exception as exc:
            errors.append(exc)

    try:
        with api_server(tmp_path, project, base_url, mode="idle", opener_log=log):
            threads = [threading.Thread(target=send) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=60)
            assert not errors
            assert [response.status_code for response in responses] == [200, 200]
            payloads = [response.json() for response in responses]
            for payload in payloads:
                assert payload["worker"]["last_error"] is None
                assert payload["worker"]["state"] in {"starting", "running"}
            assert len({payload["id"] for payload in payloads}) == 2
            with client_for(base_url) as client:
                listed = client.get("/api/v1/jobs")
                assert listed.status_code == 200
                assert len(listed.json()["tasks"]) == 2
            assert len(read_events(log)) == 1
    finally:
        stop_recorded_pids(log)


def test_killed_worker_leaves_queued_requested_search_to_run_without_click(tmp_path):
    project = make_project(tmp_path, name="killed")
    first = add_requested(project)
    handles = []

    def opener(root):
        handle = start_worker(root)
        handles.append(handle)
        return handle

    watcher = QueueWatcher(project.root, opener=opener)
    try:
        with file_lock(project.data_path / "import.lock"):
            watcher.check()
            assert len(handles) == 1
            wait_until(
                lambda: get_task(project.data_path, first.id).state == "running",
                timeout=90,
            )
            second = add_requested(project)
            handles[0].stop()
            assert handles[0].is_alive() is False
            wait_until(lambda: not worker_lock_held(project.data_path), timeout=30)
        watcher.check()
        assert len(handles) == 2
        wait_until(
            lambda: get_task(project.data_path, second.id).state == "done",
            timeout=180,
        )
        wait_until(lambda: handles[1].is_alive() is False, timeout=180)
        crashed = get_task(project.data_path, first.id)
        assert crashed.state == "failed"
        assert crashed.failure_code == "worker_crashed"
        finished = get_task(project.data_path, second.id)
        assert finished.state == "done"
        assert watcher.state()["last_error"] is None
    finally:
        for handle in handles:
            handle.stop()
