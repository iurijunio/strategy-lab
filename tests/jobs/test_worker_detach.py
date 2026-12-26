import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from job_support import make_project, make_task
from worker_support import wait_for

from strategy_lab.errors import SlabError
from strategy_lab.jobs.state import worker_process
from strategy_lab.jobs.state.worker_process import (
    WORKER_LOG_LIMIT_BYTES,
    start_worker,
)
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.tasks import get_task

ROOT = Path(__file__).resolve().parents[2]
PARENT = (
    "import json, sys\n"
    "from pathlib import Path\n"
    "from strategy_lab.jobs.state.worker_process import start_worker\n"
    "root = Path(sys.argv[1])\n"
    "marker = Path(sys.argv[2])\n"
    "handle = start_worker(root)\n"
    "marker.write_text(json.dumps({'pid': handle.pid, 'log': str(handle.log_path)}),"
    " encoding='utf-8')\n"
)
CHECK = (
    "import json, sys, time\n"
    "from pathlib import Path\n"
    "from strategy_lab.jobs.state.worker_process import start_worker\n"
    "root = Path(sys.argv[1])\n"
    "handle = start_worker(root)\n"
    "deadline = time.monotonic() + 120\n"
    "while handle.is_alive() and time.monotonic() < deadline:\n"
    "    time.sleep(0.02)\n"
    "modules = sys.modules\n"
    "ribs = sorted(n for n in modules if n == 'ribs' or n.startswith('ribs.'))\n"
    "compiled = []\n"
    "if 'numba' in modules:\n"
    "    from numba.core.dispatcher import Dispatcher\n"
    "    for module_name, module in list(modules.items()):\n"
    "        if module is None:\n"
    "            continue\n"
    "        try:\n"
    "            values = list(vars(module).values())\n"
    "        except TypeError:\n"
    "            continue\n"
    "        for value in values:\n"
    "            if isinstance(value, Dispatcher) and getattr(value, 'signatures', None):\n"
    "                compiled.append(module_name)\n"
    "print('DETACHCHECK:' + json.dumps({'alive': handle.is_alive(),"
    " 'result': handle.exit_result(), 'ribs': ribs, 'compiled': compiled}))\n"
)


def wait_handle_exit(handle, timeout=180):
    wait_for(lambda: not handle.is_alive(), timeout=timeout)
    return handle.exit_result()


def pid_alive(pid):
    if os.name == "nt":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def kill_pid(pid):
    if not pid_alive(pid):
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass


def test_start_worker_launches_detached_process_without_pipes(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    calls = []
    original = subprocess.Popen

    def spy(*args, **kwargs):
        calls.append((args, kwargs))
        return original(*args, **kwargs)

    monkeypatch.setattr(worker_process.subprocess, "Popen", spy)
    handle = start_worker(project.root)
    try:
        wait_for(lambda: len(calls) == 1, timeout=10)
        assert handle.pid > 0
        command = calls[0][0][0]
        options = calls[0][1]
        expected_root = str(project.root.absolute())
        assert Path(command[0]).is_absolute()
        assert Path(command[0]).name.lower().startswith("python")
        assert "uv" not in Path(command[0]).name.lower()
        assert command[-3] == expected_root
        assert Path(expected_root).is_absolute()
        assert command[-2] == str(project.data_path / "worker.log")
        assert Path(command[-2]).is_absolute()
        token = command[-1]
        assert token and token not in command[2]
        assert options["cwd"] == expected_root
        assert options["stdin"] == subprocess.DEVNULL
        assert options["stdout"] is not subprocess.PIPE
        assert options["stderr"] is not subprocess.PIPE
        assert options["stdout"].name == str(project.data_path / "worker.log")
        assert options["stderr"].name == str(project.data_path / "worker.log")
        if os.name == "nt":
            flags = options["creationflags"]
            assert flags & subprocess.CREATE_NO_WINDOW
            assert flags & subprocess.CREATE_NEW_PROCESS_GROUP
            assert "start_new_session" not in options
        else:
            assert options["start_new_session"] is True
        result = wait_handle_exit(handle)
        assert result is None
        log_text = (project.data_path / "worker.log").read_text(encoding="utf-8")
        assert json.loads(log_text.strip().splitlines()[-1])["status"] == "ok"
    finally:
        handle.stop()


def test_caller_never_loads_numba_or_ribs(tmp_path):
    project = make_project(tmp_path)
    result = subprocess.run(
        [sys.executable, "-c", CHECK, str(project.root)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stderr
    marker = [
        line for line in result.stdout.splitlines() if line.startswith("DETACHCHECK:")
    ]
    assert marker, result.stdout
    payload = json.loads(marker[-1][len("DETACHCHECK:") :])
    assert payload == {"alive": False, "result": None, "ribs": [], "compiled": []}


def test_child_survives_the_end_of_its_parent(tmp_path):
    project = make_project(tmp_path, marker=False)
    task = make_task(project)
    marker = tmp_path / "parent.json"
    with file_lock(project.data_path / "import.lock"):
        ran = subprocess.run(
            [sys.executable, "-c", PARENT, str(project.root), str(marker)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert ran.returncode == 0, ran.stderr
        info = json.loads(marker.read_text(encoding="utf-8"))
        pid = info["pid"]
        wait_for(
            lambda: (
                getattr(get_task(project.data_path, task.id), "state", None)
                == "running"
            ),
            timeout=180,
        )
        assert pid_alive(pid)
    try:
        wait_for(lambda: get_task(project.data_path, task.id).state == "done", 180)
        wait_for(lambda: not pid_alive(pid), timeout=180)
    finally:
        kill_pid(pid)


def test_log_rotation_keeps_current_and_one_older(tmp_path):
    project = make_project(tmp_path)
    log_path = project.data_path / "worker.log"
    backup_path = project.data_path / "worker.log.1"
    first = b"first-old-" + b"x" * WORKER_LOG_LIMIT_BYTES
    log_path.write_bytes(first)
    backup_path.write_bytes(b"older")
    handle = start_worker(project.root)
    try:
        assert wait_handle_exit(handle) is None
    finally:
        handle.stop()
    assert backup_path.read_bytes() == first
    assert sorted(path.name for path in project.data_path.glob("worker.log*")) == [
        "worker.log",
        "worker.log.1",
    ]
    current = log_path.read_text(encoding="utf-8")
    assert json.loads(current.strip().splitlines()[-1])["status"] == "ok"
    second = b"second-old-" + b"y" * WORKER_LOG_LIMIT_BYTES
    log_path.write_bytes(second)
    handle = start_worker(project.root)
    try:
        assert wait_handle_exit(handle) is None
    finally:
        handle.stop()
    assert backup_path.read_bytes() == second
    assert sorted(path.name for path in project.data_path.glob("worker.log*")) == [
        "worker.log",
        "worker.log.1",
    ]
    assert (
        json.loads(log_path.read_text(encoding="utf-8").strip().splitlines()[-1])[
            "status"
        ]
        == "ok"
    )


def test_start_failure_returns_worker_start_failed(tmp_path):
    project = make_project(tmp_path)
    (project.data_path / "worker.log").mkdir()
    with pytest.raises(SlabError) as info:
        start_worker(project.root)
    assert info.value.code == "worker_start_failed"
    assert info.value.message
    assert info.value.hint


def test_child_error_result_and_worker_running_is_normal(tmp_path):
    project = make_project(tmp_path)
    for suffix in ("", "-wal", "-shm"):
        path = project.data_path / f"slab.db{suffix}"
        if path.exists():
            path.unlink()
    (project.data_path / "slab.db").write_bytes(b"not a sqlite database")
    handle = start_worker(project.root)
    try:
        result = wait_handle_exit(handle)
    finally:
        handle.stop()
    assert result is not None
    assert result["code"] == "schema_invalid"
    assert result["message"]
    assert set(result) == {"code", "message"}


def test_worker_running_is_a_normal_ending_for_the_caller(tmp_path):
    project = make_project(tmp_path)
    with file_lock(project.data_path / "worker.lock"):
        handle = start_worker(project.root)
        try:
            result = wait_handle_exit(handle)
            assert handle.is_alive() is False
        finally:
            handle.stop()
    assert result is None


def test_two_workers_opened_together_leave_one_running_without_error(tmp_path):
    project = make_project(tmp_path, marker=False)
    task = make_task(project)
    with file_lock(project.data_path / "import.lock"):
        handles = [start_worker(project.root), start_worker(project.root)]
        try:
            wait_for(
                lambda: any(not handle.is_alive() for handle in handles),
                timeout=120,
            )
            stopped = [handle for handle in handles if not handle.is_alive()]
            running = [handle for handle in handles if handle.is_alive()]
            assert len(stopped) == 1
            assert len(running) == 1
            assert stopped[0].exit_result() is None
        finally:
            handles_snapshot = list(handles)
    try:
        for handle in handles_snapshot:
            assert wait_handle_exit(handle) is None
        wait_for(lambda: get_task(project.data_path, task.id).state == "done", 180)
    finally:
        for handle in handles_snapshot:
            handle.stop()
