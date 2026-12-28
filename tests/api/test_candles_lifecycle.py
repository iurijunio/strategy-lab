import logging
import subprocess
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

from candles_support import (
    BETA_SHEET,
    CLIENT_HEADERS,
    add_sheet,
    assert_error,
    assert_error_object,
    client_for_project,
    idle_opener,
    import_now,
    make_project,
    post_import,
    post_verify,
    wait_operation,
    write_two_months,
)

from strategy_lab.api.app import create_app
from strategy_lab.api.operations import OperationStore
from strategy_lab.config.paths import project_root

ROOT = project_root()
HOLDER = (
    "import sys, time\n"
    "from pathlib import Path\n"
    "from strategy_lab.platform.file_lock import file_lock\n"
    "lock = Path(sys.argv[1])\n"
    "ready = Path(sys.argv[2])\n"
    "with file_lock(lock):\n"
    "    ready.write_text('ready', encoding='utf-8')\n"
    "    time.sleep(60)\n"
)


def start_lock_holder(lock, ready):
    ready.parent.mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(lock), str(ready)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    deadline = time.monotonic() + 15
    while not ready.exists():
        assert process.poll() is None, process.stderr.read()
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return process


def stop_process(process):
    if process.poll() is None:
        process.kill()
    process.wait(timeout=10)
    if process.stderr is not None and not process.stderr.closed:
        process.stderr.close()


def wait_failed(client, response, code):
    assert response.status_code == 202, response.text
    done = wait_operation(client, response.json()["id"])
    assert done["state"] == "failed"
    assert done["result"] is None
    assert_error_object(done["error"], code)
    return done


def test_unexpected_error_becomes_internal_error_and_is_logged(
    tmp_path, monkeypatch, caplog
):
    root = make_project(tmp_path)
    import strategy_lab.candles as candles_module

    def boom(*args, **kwargs):
        raise RuntimeError("Z" * 300)

    monkeypatch.setattr(candles_module, "import_candles_for", boom)
    with caplog.at_level(logging.ERROR):
        with client_for_project(root) as client:
            done = wait_failed(client, post_import(client), "internal_error")
    assert "Z" not in done["error"]["message"]
    lines = [
        record.getMessage()
        for record in caplog.records
        if "Unhandled error while serving API request" in record.getMessage()
    ]
    assert len(lines) == 1
    assert "RuntimeError" in lines[0]
    assert "Z" * 200 in lines[0] and "Z" * 201 not in lines[0]


def test_lock_busy_later_fails_operation_with_import_running(tmp_path):
    root = make_project(tmp_path)
    write_two_months(root)
    (root / "data").mkdir(exist_ok=True)
    ready = tmp_path / "ready"
    process = start_lock_holder(root / "data/import.lock", ready)
    try:
        with client_for_project(root) as client:
            wait_failed(client, post_import(client), "import_running")
    finally:
        stop_process(process)


def test_second_operation_same_instrument_refused_and_other_allowed(
    tmp_path, monkeypatch
):
    root = make_project(tmp_path)
    add_sheet(root, "beta", BETA_SHEET)
    write_two_months(root)
    import strategy_lab.candles as candles_module

    entered = threading.Event()
    release = threading.Event()
    original = candles_module.import_candles_for

    def gated(root_arg, name, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(root_arg, name, **kwargs)

    monkeypatch.setattr(candles_module, "import_candles_for", gated)
    with client_for_project(root) as client:
        first = post_import(client, "alpha")
        assert first.status_code == 202
        assert entered.wait(10)
        assert_error(post_import(client, "alpha"), 409, "import_running")
        assert_error(post_verify(client, "alpha"), 409, "import_running")
        delete = client.delete("/api/v1/candles/alpha", headers=CLIENT_HEADERS)
        assert_error(delete, 409, "import_running")
        other = post_verify(client, "beta")
        assert other.status_code == 202
        other_done = wait_operation(client, other.json()["id"])
        assert other_done["state"] == "failed"
        assert_error_object(other_done["error"], "candles_not_found")
        release.set()
        done = wait_operation(client, first.json()["id"])
        assert done["state"] == "done"


def test_unknown_malformed_ids_and_restart(tmp_path):
    root = make_project(tmp_path)
    write_two_months(root)
    with client_for_project(root) as client:
        done = import_now(client)
        op_id = done["id"]
        for bad in (
            "op-999",
            "bad",
            "op-0",
            "op-01",
            "op-1x",
            "op-",
            "1",
            "op-999999999999999999999999",
        ):
            response = client.get(f"/api/v1/operations/{bad}")
            assert_error(response, 404, "operation_not_found")
    with client_for_project(root) as client:
        assert import_now(client)["id"] != op_id
        response = client.get(f"/api/v1/operations/{op_id}")
        assert_error(response, 404, "operation_not_found")
        listed = client.get("/api/v1/candles").json()["instruments"][0]
        assert listed["count"] == 3


def test_thread_that_cannot_start_leaves_instrument_free(monkeypatch):
    store = OperationStore()

    def refuse(self):
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", refuse)
        with pytest.raises(RuntimeError):
            store.start("import", "alpha", dict)
    store.raise_if_busy("alpha")
    started = store.start("import", "alpha", dict)
    store.wait()
    assert store.get(started["id"])["state"] == "done"


def test_finished_operations_bounded_and_running_kept(tmp_path, monkeypatch):
    root = make_project(tmp_path)
    add_sheet(root, "beta", BETA_SHEET)
    write_two_months(root)
    import strategy_lab.candles as candles_module
    from strategy_lab.api.operations import MAX_FINISHED_OPERATIONS

    entered = threading.Event()
    release = threading.Event()
    original = candles_module.import_candles_for

    def gated(root_arg, name, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(root_arg, name, **kwargs)

    monkeypatch.setattr(candles_module, "import_candles_for", gated)
    with client_for_project(root) as client:
        running = post_import(client, "alpha").json()
        assert entered.wait(10)
        finished = []
        for _ in range(MAX_FINISHED_OPERATIONS + 3):
            response = post_verify(client, "beta")
            assert response.status_code == 202
            finished.append(wait_operation(client, response.json()["id"])["id"])
        kept_running = client.get(f"/api/v1/operations/{running['id']}")
        assert kept_running.status_code == 200
        assert kept_running.json()["state"] == "running"
        for old_id in finished[:3]:
            response = client.get(f"/api/v1/operations/{old_id}")
            assert_error(response, 404, "operation_not_found")
        for new_id in finished[-3:]:
            assert client.get(f"/api/v1/operations/{new_id}").status_code == 200
        release.set()
        assert wait_operation(client, running["id"])["state"] == "done"


def test_health_answers_quickly_while_operation_runs(tmp_path, monkeypatch):
    root = make_project(tmp_path)
    write_two_months(root)
    import strategy_lab.candles as candles_module

    entered = threading.Event()
    release = threading.Event()
    original = candles_module.import_candles_for

    def gated(root_arg, name, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(root_arg, name, **kwargs)

    monkeypatch.setattr(candles_module, "import_candles_for", gated)
    with client_for_project(root) as client:
        response = post_import(client)
        assert response.status_code == 202
        assert entered.wait(10)
        begin = time.monotonic()
        health = client.get("/api/v1/health")
        elapsed = time.monotonic() - begin
        assert health.status_code == 200
        assert elapsed < 1.0
        release.set()
        assert wait_operation(client, response.json()["id"])["state"] == "done"


def test_shutdown_waits_for_running_operation(tmp_path, monkeypatch):
    root = make_project(tmp_path)
    write_two_months(root)
    import strategy_lab.candles as candles_module

    original = candles_module.import_candles_for

    def slow(root_arg, name, **kwargs):
        time.sleep(0.4)
        return original(root_arg, name, **kwargs)

    monkeypatch.setattr(candles_module, "import_candles_for", slow)
    app = create_app(root, worker_opener=idle_opener)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = post_import(client)
        assert response.status_code == 202
        op_id = response.json()["id"]
        begin = time.monotonic()
    elapsed = time.monotonic() - begin
    assert elapsed >= 0.15
    assert app.state.operations.get(op_id)["state"] == "done"
    assert (root / "data/candles/alpha/2024-01/v1.parquet").is_file()
