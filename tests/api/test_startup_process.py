import json
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import pytest

from strategy_lab.api import server
from strategy_lab.api import startup as api_startup
from strategy_lab.config.paths import project_root
from strategy_lab.platform import startup as platform_startup
from strategy_lab.platform.bounded_log import LOG_LIMIT_BYTES

ROOT = project_root()
VALUE = "strategy-lab-api"


def _winreg():
    if sys.platform != "win32":
        pytest.skip("Windows registry is not available")
    import winreg

    return winreg


def _remove_tree(winreg, key_path):
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            key_path,
            0,
            winreg.KEY_READ | winreg.KEY_WRITE,
        ) as key:
            while True:
                try:
                    name, _, _ = winreg.EnumValue(key, 0)
                except OSError:
                    break
                winreg.DeleteValue(key, name)
    except FileNotFoundError:
        return
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
    except FileNotFoundError:
        pass


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_project(root, port):
    shutil.copytree(ROOT / "configs" / "defaults", root / "configs" / "defaults")
    (root / "configs" / "api.json").write_text(
        json.dumps({"host": "127.0.0.1", "port": port}),
        encoding="utf-8",
    )


def wait_health(process, base_url, timeout=60):
    deadline = time.monotonic() + timeout
    with httpx.Client(timeout=1.0, trust_env=False) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise AssertionError(f"API exited early with code {process.returncode}")
            try:
                response = client.get(f"{base_url}/api/v1/health")
                if response.status_code == 200:
                    return response.json()
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
    raise AssertionError("API did not answer in time")


def wait_log_contains(path, text, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            content = path.read_text(encoding="utf-8", errors="replace")
            if text in content:
                return content
        time.sleep(0.05)
    raise AssertionError(f"Log {path} did not contain {text!r}")


def stop_process(process):
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=15)


def visible_windows(pid):
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    user32.EnumWindows(callback_type(callback), 0)
    return found


@pytest.mark.skipif(sys.platform != "win32", reason="pythonw.exe is Windows only")
def test_stored_command_starts_api_without_window_and_logs_busy_port(tmp_path):
    winreg = _winreg()
    key_path = rf"Software\strategy-lab-test-{uuid.uuid4().hex}"
    port = free_port()
    root = tmp_path / "meu projeto ação"
    make_project(root, port)
    data = root / "data"
    data.mkdir()
    log_path = data / "api.log"
    backup_path = data / "api.log.1"
    old = b"old-api-log-marker\n" + b"x" * LOG_LIMIT_BYTES
    log_path.write_bytes(old)
    outside = tmp_path / "outside"
    outside.mkdir()
    base_url = f"http://127.0.0.1:{port}"
    process = None
    try:
        stored = api_startup.run_startup(root, "on", key_path=key_path)
        command = stored["command"]
        assert command == api_startup.startup_command(root)
        executable = Path(command.split(" -m ")[0].strip('"'))
        assert executable.name.lower() == "pythonw.exe"
        assert executable.is_absolute()
        assert f'"{root.resolve()}"' in command
        assert platform_startup.read_value(key_path, VALUE) == (True, command)

        process = subprocess.Popen(
            command,
            cwd=outside,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        health = wait_health(process, base_url)
        assert health["status"] == "ok"
        log_text = wait_log_contains(log_path, "Application startup complete")
        assert backup_path.read_bytes().startswith(old)
        assert log_path.stat().st_size < LOG_LIMIT_BYTES
        assert "old-api-log-marker" not in log_text
        assert "/api/v1/health" not in log_text
        assert visible_windows(process.pid) == []

        second = subprocess.run(
            command,
            cwd=outside,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
        assert second.returncode == 1
        second_text = wait_log_contains(log_path, "api_port_in_use")
        assert log_path.stat().st_size < LOG_LIMIT_BYTES
        assert "/api/v1/health" not in second_text
        assert "Traceback" not in second_text
    finally:
        if process is not None:
            stop_process(process)
        _remove_tree(winreg, key_path)


def test_logged_api_shutdown_is_safe_when_reopen_fails(project, monkeypatch):
    from strategy_lab.platform import bounded_log

    original = bounded_log.open_log
    calls = []

    def flaky(path, *, newline=None):
        calls.append(path)
        if len(calls) == 1:
            return original(path, newline=newline)
        raise OSError("cannot reopen log")

    monkeypatch.setattr(bounded_log, "open_log", flaky)
    monkeypatch.setattr(server, "LOG_LIMIT_BYTES", 128)

    def fake_run(root, *, src_root=None):
        sys.stdout.write("a" * 200 + "\n")
        sys.stdout.flush()
        sys.stderr.write("b" * 200 + "\n")

    monkeypatch.setattr(server, "run_api", fake_run)
    assert server.run_logged_api(project) == 0
    assert len(calls) >= 2
    assert sys.stdout is not None
    assert sys.stderr is not None
