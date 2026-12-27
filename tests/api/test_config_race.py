import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from strategy_lab.platform import file_lock as file_lock_module

ROOT = Path(__file__).resolve().parents[2]
HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}
CHILD = r"""
import sys, time
from pathlib import Path
from strategy_lab.config.lock import config_lock
from strategy_lab.config.paths import user_path
root = Path(sys.argv[1])
sync = Path(sys.argv[2])
with config_lock(root):
    (sync / "ready").write_text("1", encoding="utf-8")
    while not (sync / "write").exists():
        time.sleep(0.001)
    path = user_path(root, "device")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{\n  "max_parallel_jobs": 8\n}\n', encoding="utf-8")
"""


def wait_for_file(path, process):
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        if path.exists():
            return
        code = process.poll()
        if code is not None:
            raise AssertionError(f"child exited early: {process.stderr.read()}")
        time.sleep(0.001)
    raise AssertionError(f"barrier file was not created: {path.name}")


def wait_for_lock_and_call(
    client,
    project,
    tmp_path,
    monkeypatch,
    method,
    path,
    body,
):
    sync = tmp_path / "sync"
    sync.mkdir()
    process = subprocess.Popen(
        [sys.executable, "-c", CHILD, str(project), str(sync)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    condition = threading.Condition()
    state = {"waiting": False, "done": False}
    order = []
    original_acquire = file_lock_module._acquire_once

    def tracked_acquire(handle):
        acquired = original_acquire(handle)
        if not acquired:
            with condition:
                state["waiting"] = True
                condition.notify_all()
        return acquired

    monkeypatch.setattr(file_lock_module, "_acquire_once", tracked_acquire)

    def coordinator():
        with condition:
            while not state["waiting"] and not state["done"]:
                condition.wait()
            order.append(state["waiting"])
        (sync / "write").write_text("1", encoding="utf-8")

    worker = threading.Thread(target=coordinator)
    try:
        wait_for_file(sync / "ready", process)
        worker.start()
        try:
            response = client.request(
                method,
                path,
                params={"name": "device"},
                json=body,
                headers=HEADERS,
            )
        finally:
            with condition:
                state["done"] = True
                condition.notify_all()
        worker.join(timeout=30)
        assert not worker.is_alive()
        _, err = process.communicate(timeout=30)
        assert process.returncode == 0, err
        assert order == [True], "API did not wait for the configuration lock"
        assert response.status_code == 200, response.text
        return response
    finally:
        if worker.is_alive():
            (sync / "write").write_text("1", encoding="utf-8")
            worker.join(timeout=10)
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)


def test_api_patch_waits_for_lock_process_and_keeps_both_changes(
    client, project, tmp_path, monkeypatch
):
    response = wait_for_lock_and_call(
        client,
        project,
        tmp_path,
        monkeypatch,
        "PATCH",
        "/api/v1/config",
        {"changes": {"data_path": "storage"}},
    )
    data = json.loads((project / "configs" / "device.json").read_text(encoding="utf-8"))
    assert data == {"max_parallel_jobs": 8, "data_path": "storage"}
    assert response.json()["fields"]["data_path"]["value"] == "storage"


def test_api_reset_waits_for_lock_process_and_deletes_holder_write(
    client, project, tmp_path, monkeypatch
):
    response = wait_for_lock_and_call(
        client,
        project,
        tmp_path,
        monkeypatch,
        "POST",
        "/api/v1/config/reset",
        {},
    )
    user = project / "configs" / "device.json"
    assert not user.exists()
    assert response.json()["fields"]["max_parallel_jobs"]["origin"] == "factory"
