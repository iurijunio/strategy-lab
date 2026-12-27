import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from strategy_lab.config.paths import project_root

ROOT = project_root()
CHILD = r"""
import sys
from strategy_lab.cli.main import main
raise SystemExit(main(["api"], sys.argv[1]))
"""


def make_project(tmp_path, port=None, host="127.0.0.1"):
    root = tmp_path / "project"
    shutil.copytree(
        ROOT / "configs" / "defaults",
        root / "configs" / "defaults",
    )
    if port is not None:
        (root / "configs" / "api.json").write_text(
            json.dumps({"host": host, "port": port}),
            encoding="utf-8",
        )
    return root


def free_port(host="127.0.0.1"):
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return sock.getsockname()[1]


def start_server(root, script=CHILD):
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    return subprocess.Popen(
        [sys.executable, "-c", script, str(root)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=flags,
    )


def wait_ready(process, base_url, timeout=60):
    deadline = time.monotonic() + timeout
    client = httpx.Client(timeout=5.0, trust_env=False)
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
            time.sleep(0.05)
    finally:
        client.close()
    raise AssertionError("server did not answer in time")


def stop_server(process, timeout=20):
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
