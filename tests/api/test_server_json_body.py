import json
import socket
import struct

import httpx
import pytest

from server_support import (
    free_port,
    make_project,
    start_server,
    stop_server,
    wait_ready,
)

HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}
BOOM_CHILD = r"""
import json, os, signal, sys
from pathlib import Path
import uvicorn
from strategy_lab.api.app import create_app

root = Path(sys.argv[1])
app = create_app(root)

@app.get("/api/v1/_test/boom")
def boom():
    raise RuntimeError("secret detail 123 " + "x" * 10000)

settings = json.loads((root / "configs" / "api.json").read_text(encoding="utf-8"))
previous = None
if os.name == "nt":
    previous = signal.signal(signal.SIGBREAK, signal.default_int_handler)
try:
    uvicorn.run(
        app,
        host=settings["host"],
        port=settings["port"],
        log_level="info",
        access_log=False,
    )
except KeyboardInterrupt:
    pass
finally:
    if previous is not None:
        signal.signal(signal.SIGBREAK, previous)
"""


def partial_json_request(port, method, target, prefix, reset=False):
    sock = socket.create_connection(("127.0.0.1", port), timeout=10)
    try:
        if reset:
            sock.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_LINGER,
                struct.pack("ii", 1, 0),
            )
        lines = [
            f"{method} {target} HTTP/1.1",
            f"Host: 127.0.0.1:{port}",
            "X-Slab-Client: 1",
            "Content-Type: application/json",
            "Content-Length: 500",
            "Connection: close",
        ]
        payload = ("\r\n".join(lines) + "\r\n\r\n" + prefix).encode("utf-8")
        sock.sendall(payload)
        if not reset:
            sock.shutdown(socket.SHUT_WR)
    finally:
        sock.close()


def test_disconnect_mid_json_body_is_quiet_and_server_stays_responsive(tmp_path):
    port = free_port()
    root = make_project(tmp_path, port)
    base_url = f"http://127.0.0.1:{port}"
    process = start_server(root)
    try:
        wait_ready(process, base_url)
        cases = [
            ("PATCH", "/api/v1/config?name=device", '{"changes":', False),
            ("GET", "/api/v1/config?name=device", '{"x":', False),
            ("PATCH", "/api/v1/config?name=device", '{"changes":', True),
        ]
        with httpx.Client(base_url=base_url, timeout=30.0, trust_env=False) as client:
            for method, target, prefix, reset in cases:
                partial_json_request(port, method, target, prefix, reset)
                health = client.get("/api/v1/health")
                assert health.status_code == 200
                assert health.json()["status"] == "ok"
        assert not (root / "configs" / "device.json").exists()
        assert not (root / "configs" / "instruments" / ".device.lock").exists()
    finally:
        out, err = stop_server(process)
    assert process.returncode == 0, (out, err)
    assert "Traceback" not in err
    assert "Unhandled error" not in err
    assert "ClientDisconnect" not in err


def test_deep_nesting_returns_usage_error_and_health_survives(tmp_path):
    port = free_port()
    root = make_project(tmp_path, port)
    base_url = f"http://127.0.0.1:{port}"
    process = start_server(root)
    try:
        wait_ready(process, base_url)
        with httpx.Client(base_url=base_url, timeout=30.0, trust_env=False) as client:
            for depth in (400, 600, 1000, 20000):
                nested = "[" * depth + "]" * depth
                raw = '{"changes": {"data_path": ' + nested + "}}"
                response = client.patch(
                    "/api/v1/config?name=device",
                    content=raw,
                    headers=HEADERS,
                )
                assert response.status_code == 400
                payload = response.json()
                assert payload["code"] == "usage_error"
                assert payload["message"] and payload["hint"]
                assert "detail" not in payload
                health = client.get("/api/v1/health")
                assert health.status_code == 200
        assert not (root / "configs" / "device.json").exists()
        assert not (root / "configs" / "instruments" / ".device.lock").exists()
    finally:
        out, err = stop_server(process)
    assert process.returncode == 0, (out, err)
    assert "Traceback" not in err


def test_unexpected_endpoint_exception_does_not_hang_real_server(tmp_path):
    port = free_port()
    root = make_project(tmp_path, port)
    base_url = f"http://127.0.0.1:{port}"
    process = start_server(root, BOOM_CHILD)
    try:
        wait_ready(process, base_url)
        with httpx.Client(base_url=base_url, timeout=30.0, trust_env=False) as client:
            boom = client.get("/api/v1/_test/boom")
            assert boom.status_code == 500
            payload = boom.json()
            assert payload["code"] == "internal_error"
            assert "secret detail 123" not in boom.text
            health = client.get("/api/v1/health")
            assert health.status_code == 200
    finally:
        out, err = stop_server(process)
    assert process.returncode == 0, (out, err)
    assert "Traceback" not in err
