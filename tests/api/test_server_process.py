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
import pytest

from strategy_lab.api.server import _bind_socket
from strategy_lab.cli.main import main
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


def start_server(root):
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    return subprocess.Popen(
        [sys.executable, "-c", CHILD, str(root)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=flags,
    )


def wait_ready(process, base_url, timeout=60):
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


def test_real_server_serves_health_device_preflight_and_refusal(tmp_path):
    port = free_port()
    root = make_project(tmp_path, port)
    base_url = f"http://127.0.0.1:{port}"
    process = start_server(root)
    try:
        wait_ready(process, base_url)
        client = httpx.Client(base_url=base_url, timeout=10.0, trust_env=False)
        try:
            health = client.get("/api/v1/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"
            device = client.get("/api/v1/device")
            assert device.status_code == 200
            assert device.json()["available_cores"] >= 1
            preflight = client.options(
                "/api/v1/health",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type, X-Slab-Client",
                },
            )
            assert preflight.status_code == 200
            assert (
                preflight.headers["access-control-allow-origin"]
                == "http://localhost:5173"
            )
            refused = client.get(
                "/api/v1/health", headers={"Origin": "http://localhost.evil.com"}
            )
            assert refused.status_code == 403
            assert refused.json()["code"] == "origin_refused"
        finally:
            client.close()
        second = subprocess.run(
            [sys.executable, "-c", CHILD, str(root)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert second.returncode == 1
        assert second.stdout == ""
        payload = json.loads(second.stderr.strip().splitlines()[-1])
        assert payload["code"] == "api_port_in_use"
        assert payload["message"] and payload["hint"]
    finally:
        out, err = stop_server(process)
    assert process.returncode == 0, (out, err)


def test_busy_port_gives_json_error_without_starting(tmp_path, capsys):
    port = free_port()
    root = make_project(tmp_path, port)
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        holder.bind(("127.0.0.1", port))
        holder.listen(1)
        code = main(["api"], root)
        captured = capsys.readouterr()
    finally:
        holder.close()
    assert code == 1
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["code"] == "api_port_in_use"
    assert payload["message"] and payload["hint"]
    assert "Traceback" not in captured.err


def has_ipv6_loopback():
    try:
        probe = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        try:
            probe.bind(("::1", 0))
        finally:
            probe.close()
    except OSError:
        return False
    return True


def test_bind_socket_uses_configured_ipv4_loopback():
    sock = _bind_socket("127.0.0.1", 0)
    try:
        assert sock.family == socket.AF_INET
        assert sock.getsockname()[0] == "127.0.0.1"
    finally:
        sock.close()


def test_bind_socket_uses_configured_ipv6_loopback():
    if not has_ipv6_loopback():
        pytest.skip("IPv6 loopback is not available")
    sock = _bind_socket("::1", 0)
    try:
        assert sock.family == socket.AF_INET6
        assert sock.getsockname()[0] == "::1"
    finally:
        sock.close()


def test_server_binds_configured_ipv6_loopback(tmp_path):
    if not has_ipv6_loopback():
        pytest.skip("IPv6 loopback is not available")
    port = free_port("::1")
    root = make_project(tmp_path, port, host="::1")
    base_url = f"http://[::1]:{port}"
    process = start_server(root)
    try:
        wait_ready(process, base_url)
        with httpx.Client(base_url=base_url, timeout=10.0, trust_env=False) as client:
            assert client.get("/api/v1/health").status_code == 200
    finally:
        out, err = stop_server(process)
    assert process.returncode == 0, (out, err)
