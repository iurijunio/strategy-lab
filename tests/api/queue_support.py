from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
JOBS_TESTS = Path(__file__).resolve().parents[1] / "jobs"
if str(JOBS_TESTS) not in sys.path:
    sys.path.insert(0, str(JOBS_TESTS))

from search_support import snapshot
from job_support import (
    INSTRUMENT,
    STRATEGY_NAME,
    make_project,
    make_task,
    result_folder,
    tree_hashes,
)

HEADERS = {"X-Slab-Client": "1"}
JSON_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}
TWO_ROUNDS = {"exit_modes": ["no_signal_exit", "opposite_signal"]}

SERVER_SCRIPT = r"""
import json, os, signal, sys, threading
from pathlib import Path
import uvicorn
from strategy_lab.api.app import create_app
from strategy_lab.api.server import _bind_socket
from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.jobs.state import worker_process
root = Path(sys.argv[1])
mode = sys.argv[2]
log_path = Path(sys.argv[3]) if sys.argv[3] else None
interval = float(sys.argv[4])
log_lock = threading.Lock()
def record(event, pid):
    if log_path is None:
        return
    with log_lock:
        with open(log_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"event": event, "pid": pid}) + "\n")
class IdleWorker:
    pid = 0
    def is_alive(self):
        return True
    def exit_result(self):
        return None
    def stop(self):
        pass
class ScriptedWorker:
    pid = 0
    def __init__(self, dead_immediately=False, alive_once=False):
        self.dead_immediately = dead_immediately
        self.alive_once = alive_once
        self.calls = 0
    def is_alive(self):
        if self.dead_immediately:
            return False
        self.calls += 1
        if self.alive_once and self.calls > 1:
            return False
        return True
    def exit_result(self):
        return None
    def stop(self):
        pass
open_count = [0]
def opener(root_path):
    index = open_count[0]
    open_count[0] += 1
    if mode == "idle":
        record("open", 0)
        return IdleWorker()
    if mode == "dead_first":
        record("open", 0)
        return ScriptedWorker(dead_immediately=True) if index == 0 else IdleWorker()
    if mode == "exit_after_resume":
        record("open", 0)
        return ScriptedWorker(alive_once=True) if index == 0 else IdleWorker()
    if mode == "failing":
        record("open", -1)
        raise SlabError(
            "worker_start_failed",
            "Could not start the worker process: test failure.",
            "Check that the Python environment can start the worker.",
        )
    handle = worker_process.start_worker(root_path)
    record("open", handle.pid)
    return handle
loaded = load_config(root, "api")
host = loaded.model.host
port = loaded.model.port
app = create_app(
    root,
    allowed_origins=loaded.model.allowed_origins,
    worker_opener=opener,
    watcher_interval=interval,
)
sock = _bind_socket(host, port)
config = uvicorn.Config(app, host=host, port=port, log_level="error", access_log=False)
server = uvicorn.Server(config)
previous = None
if os.name == "nt":
    previous = signal.signal(signal.SIGBREAK, signal.default_int_handler)
try:
    server.run(sockets=[sock])
except KeyboardInterrupt:
    pass
finally:
    if previous is not None:
        signal.signal(signal.SIGBREAK, previous)
    sock.close()
"""


def free_port(host="127.0.0.1"):
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return sock.getsockname()[1]


def make_api_project(
    tmp_path: Path,
    *,
    name: str = "project",
    port: int | None = None,
    **kwargs,
):
    project = make_project(tmp_path, name=name, **kwargs)
    default_api = ROOT / "configs" / "defaults" / "api.json"
    target_default = project.root / "configs" / "defaults" / "api.json"
    target_default.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(default_api, target_default)
    chosen = free_port() if port is None else port
    (project.root / "configs" / "api.json").write_text(
        json.dumps({"host": "127.0.0.1", "port": chosen}),
        encoding="utf-8",
    )
    base_url = f"http://127.0.0.1:{chosen}"
    return project, base_url


def start_server(
    tmp_path: Path,
    root: Path,
    *,
    mode: str = "real",
    interval: float = 0.05,
    opener_log: Path | None = None,
):
    script = tmp_path / f"api_server_{mode}_{free_port()}.py"
    script.write_text(SERVER_SCRIPT, encoding="utf-8")
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    return subprocess.Popen(
        [
            sys.executable,
            str(script),
            str(root),
            mode,
            str(opener_log) if opener_log is not None else "",
            str(interval),
        ],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=flags,
    )


def wait_ready(process, base_url, timeout=60.0):
    deadline = time.monotonic() + timeout
    client = httpx.Client(timeout=1.0, trust_env=False)
    try:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                out, err = process.communicate(timeout=5)
                raise AssertionError(
                    f"server exited early: {process.returncode}: {out} {err}"
                )
            try:
                response = client.get(f"{base_url}/api/v1/health")
                if response.status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.03)
    finally:
        client.close()
    raise AssertionError("server did not answer in time")


def stop_server(process, timeout=30):
    if process.poll() is not None:
        return process.communicate(timeout=5)
    if os.name == "nt":
        process.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        process.send_signal(signal.SIGINT)
    try:
        return process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            return process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            return process.communicate(timeout=timeout)


def client_for(base_url):
    return httpx.Client(base_url=base_url, timeout=30.0, trust_env=False)


def wait_until(predicate, timeout=90.0, interval=0.02, process=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        if process is not None and process.poll() is not None:
            out, err = process.communicate(timeout=5)
            raise AssertionError(
                f"server exited early: {process.returncode}: {out} {err}"
            )
        time.sleep(interval)
    raise AssertionError("condition was not reached in time")


def read_events(log_path: Path):
    if not log_path.exists():
        return []
    events = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            events.append(json.loads(line))
    return events


def stop_recorded_pids(log_path: Path):
    for event in read_events(log_path):
        pid = event.get("pid")
        if not isinstance(pid, int) or pid <= 0:
            continue
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                check=False,
            )
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass


@contextmanager
def api_server(tmp_path, project, base_url, **kwargs):
    process = start_server(tmp_path, project.root, **kwargs)
    try:
        wait_ready(process, base_url)
        yield process
    finally:
        stop_server(process)
