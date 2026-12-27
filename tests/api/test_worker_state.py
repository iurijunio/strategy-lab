import subprocess
import sys
import time
from pathlib import Path

import pytest
from search_support import post_search

import strategy_lab.platform.file_lock as platform_file_lock
from strategy_lab.api.worker_state import worker_state
from strategy_lab.errors import SlabError
from strategy_lab.jobs.state import worker_lock as worker_lock_module
from strategy_lab.jobs.state.worker_lock import worker_lock_held
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.tasks import list_tasks

ROOT = Path(__file__).resolve().parents[2]
HOLDER_SCRIPT = """
import sys, time
from pathlib import Path
from strategy_lab.platform.file_lock import file_lock
lock = Path(sys.argv[1])
ready = Path(sys.argv[2])
with file_lock(lock, code='worker_running', hint='held'):
    ready.write_text('ready', encoding='utf-8')
    time.sleep(30)
"""


def stop_process(process):
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def hold_lock_in_other_process(tmp_path, lock_path):
    script = tmp_path / "holder.py"
    script.write_text(HOLDER_SCRIPT, encoding="utf-8")
    ready = tmp_path / "holder.ready"
    process = subprocess.Popen(
        [sys.executable, str(script), str(lock_path), str(ready)],
        cwd=ROOT,
    )
    try:
        deadline = time.monotonic() + 20
        while not ready.exists():
            if time.monotonic() >= deadline:
                raise AssertionError("lock holder did not start")
            time.sleep(0.02)
    except Exception:
        stop_process(process)
        raise
    return process


def test_worker_lock_held_absent_file_is_false_and_creates_nothing(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    assert worker_lock_held(data) is False
    assert list(data.iterdir()) == []
    missing = tmp_path / "missing"
    assert worker_lock_held(missing) is False
    assert not missing.exists()


def test_worker_lock_held_free_file_is_false_and_lock_is_available(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    lock = data / "worker.lock"
    lock.write_bytes(b"")
    assert worker_lock_held(data) is False
    taken = False
    with file_lock(lock):
        taken = True
    assert taken is True
    assert worker_lock_held(data) is False


def test_worker_lock_held_reports_lock_from_another_process(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    lock = data / "worker.lock"
    process = hold_lock_in_other_process(tmp_path, lock)
    try:
        assert worker_lock_held(data) is True
    finally:
        stop_process(process)


def test_worker_lock_held_checks_once_without_waiting(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (data / "worker.lock").write_bytes(b"")
    attempts = []
    slept = []
    now = [0.0]

    def refuse(handle):
        attempts.append(1)
        return False

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    real_wait = worker_lock_module.LockWait

    def fake_wait(*, timeout_seconds, poll_seconds):
        return real_wait(
            timeout_seconds=timeout_seconds,
            poll_seconds=poll_seconds,
            clock=lambda: now[0],
            sleep=sleep,
        )

    monkeypatch.setattr(platform_file_lock, "_acquire_once", refuse)
    monkeypatch.setattr(worker_lock_module, "LockWait", fake_wait)
    assert worker_lock_held(data) is True
    assert attempts == [1]
    assert slept == []


def test_worker_lock_held_directory_raises_internal_error(tmp_path):
    data = tmp_path / "data"
    (data / "worker.lock").mkdir(parents=True)
    with pytest.raises(SlabError) as info:
        worker_lock_held(data)
    assert info.value.code == "internal_error"
    assert "worker.lock" in info.value.message
    assert str(data) in info.value.message
    assert info.value.hint


def test_fresh_project_worker_state_is_stopped(client, project):
    assert worker_state(project) == {
        "state": "stopped",
        "started_at": None,
        "last_error": None,
    }
    assert not (project / "data").exists()
    response = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "run": False},
    )
    assert response.status_code == 200
    assert response.json()["worker"] == {
        "state": "stopped",
        "started_at": None,
        "last_error": None,
    }


def test_create_with_lock_directory_queues_once_and_reports_last_error(client, project):
    lock = project / "data" / "worker.lock"
    lock.mkdir(parents=True)
    response = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "run": False},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["worker"]["state"] == "stopped"
    assert payload["worker"]["started_at"] is None
    error = payload["worker"]["last_error"]
    assert set(error) == {"code", "message"}
    assert error["code"] == "internal_error"
    assert "worker.lock" in error["message"]
    assert [task.id for task in list_tasks(project / "data")] == [payload["id"]]


def test_create_with_lock_oserror_queues_once_and_reports_last_error(
    client, project, monkeypatch
):
    data = project / "data"
    data.mkdir()
    (data / "worker.lock").write_bytes(b"")

    def denied(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(worker_lock_module, "file_lock", denied)
    response = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "run": False},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["worker"]["state"] == "stopped"
    assert payload["worker"]["started_at"] is None
    error = payload["worker"]["last_error"]
    assert set(error) == {"code", "message"}
    assert error["code"] == "internal_error"
    assert "worker.lock" in error["message"]
    assert [task.id for task in list_tasks(project / "data")] == [payload["id"]]
