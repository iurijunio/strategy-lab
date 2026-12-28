import ctypes
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from job_support import make_project, make_task
from line_support import Quiet

from strategy_lab.jobs.manage import line_process
from strategy_lab.jobs.prepare.signature import code_signature
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.mining.files.line_ids import format_line_id
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task

ROOT = Path(__file__).resolve().parents[2]


def _interpreter():
    base = line_process._base_interpreter()
    return sys.executable if base is None else str(base)


def _make_line_search(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    answer = run_worker(project.root, stream=Quiet(), signature=code_signature())
    assert answer["tasks"][0]["state"] == "done"
    rounds = list_rounds(project.data_path, task.id)
    folder = project.data_path / get_task(project.data_path, task.id).result_folder
    assert read_round(folder, rounds[0].round_key).lines
    return project, task, format_line_id(1, 0)


def _pid_alive(pid):
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        kernel.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _kill_pid(pid):
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x0001, False, int(pid))
        if not handle:
            return
        try:
            kernel.TerminateProcess(handle, 1)
        finally:
            kernel.CloseHandle(handle)
        return
    try:
        os.kill(int(pid), signal.SIGKILL)
    except ProcessLookupError:
        pass


def _wait_until(predicate, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return bool(predicate())


def _start_parent(script, args, tmp_path):
    command = [
        _interpreter(),
        "-I",
        str(script),
        *[str(value) for value in args],
    ]
    options = {}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.Popen(
        command,
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=line_process._environment(),
        **options,
    )


PARENT_ONE = """
import sys
from pathlib import Path
from strategy_lab.jobs.manage import line_process
root = Path(sys.argv[1])
task_id = int(sys.argv[2])
line_id = sys.argv[3]
line_file = Path(sys.argv[4])
ready = Path(sys.argv[5])
original = line_process.subprocess.Popen
def recording(*args, **kwargs):
    process = original(*args, **kwargs)
    line_file.write_text(str(process.pid), encoding="utf-8")
    ready.write_text("1", encoding="utf-8")
    return process
line_process.subprocess.Popen = recording
line_process.open_line(root, task_id, line_id, timeout=120)
"""


PARENT_TWO = """
import subprocess
import sys
from pathlib import Path
from strategy_lab.jobs.manage import line_process
from strategy_lab.jobs.state.worker_process import _process_options
root = Path(sys.argv[1])
task_id = int(sys.argv[2])
line_id = sys.argv[3]
line_file = Path(sys.argv[4])
other_file = Path(sys.argv[5])
ready = Path(sys.argv[6])
other_log = Path(sys.argv[7])
interpreter = sys.argv[8]
original = line_process.subprocess.Popen
def recording(*args, **kwargs):
    process = original(*args, **kwargs)
    line_file.write_text(str(process.pid), encoding="utf-8")
    with open(other_log, "ab") as handle:
        other = original(
            [interpreter, "-I", "-c", "import time; time.sleep(30)"],
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=handle,
            **_process_options(),
        )
    other_file.write_text(str(other.pid), encoding="utf-8")
    ready.write_text("1", encoding="utf-8")
    return process
line_process.subprocess.Popen = recording
line_process.open_line(root, task_id, line_id, timeout=120)
"""


def test_parent_death_ends_line_child(tmp_path):
    project, task, line_id = _make_line_search(tmp_path)
    script = tmp_path / "parent_one.py"
    script.write_text(PARENT_ONE, encoding="utf-8")
    line_file = tmp_path / "line.pid"
    ready = tmp_path / "ready"
    parent = _start_parent(
        script,
        [project.root, task.id, line_id, line_file, ready],
        tmp_path,
    )
    line_pid = None
    try:
        assert _wait_until(ready.exists, 20.0)
        line_pid = int(line_file.read_text(encoding="utf-8"))
        assert _pid_alive(line_pid)
        parent.kill()
        parent.wait(timeout=10)
        assert _wait_until(lambda: not _pid_alive(line_pid), 1.5)
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait(timeout=10)
        if line_pid is not None and _pid_alive(line_pid):
            _kill_pid(line_pid)


def test_parent_death_ends_line_child_with_worker_like_child_alive(tmp_path):
    project, task, line_id = _make_line_search(tmp_path)
    script = tmp_path / "parent_two.py"
    script.write_text(PARENT_TWO, encoding="utf-8")
    line_file = tmp_path / "line.pid"
    other_file = tmp_path / "other.pid"
    ready = tmp_path / "ready"
    other_log = tmp_path / "other.log"
    parent = _start_parent(
        script,
        [
            project.root,
            task.id,
            line_id,
            line_file,
            other_file,
            ready,
            other_log,
            _interpreter(),
        ],
        tmp_path,
    )
    line_pid = None
    other_pid = None
    try:
        assert _wait_until(ready.exists, 20.0)
        line_pid = int(line_file.read_text(encoding="utf-8"))
        other_pid = int(other_file.read_text(encoding="utf-8"))
        assert _pid_alive(line_pid)
        assert _pid_alive(other_pid)
        parent.kill()
        parent.wait(timeout=10)
        assert _wait_until(lambda: not _pid_alive(line_pid), 1.5)
        assert _pid_alive(other_pid)
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait(timeout=10)
        if other_pid is not None and _pid_alive(other_pid):
            _kill_pid(other_pid)
        if line_pid is not None and _pid_alive(line_pid):
            _kill_pid(line_pid)
