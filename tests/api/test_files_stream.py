import asyncio
import threading
import time
from datetime import datetime

from files_support import (
    UPLOAD_HEADERS,
    assert_error,
    assert_unchanged,
    leftovers,
    parquet_bytes,
    row,
    source_snapshot,
)
from strategy_lab import uploads


def scope_for(method, path, query=b"", headers=None):
    raw_headers = [(b"host", b"127.0.0.1")]
    for key, value in (headers or {}).items():
        raw_headers.append((key.lower().encode(), value.encode()))
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query,
        "root_path": "",
        "headers": raw_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8765),
    }


def response_of(messages):
    status = None
    body = b""
    for message in messages:
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body":
            body += message.get("body", b"")
    return status, body


def test_size_limit_uses_small_patched_value_and_changes_nothing(
    client, project, monkeypatch
):
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 64)
    before = source_snapshot(project)
    response = client.post(
        "/api/v1/instruments/win/files",
        params={"name": "data"},
        content=parquet_bytes([row(datetime(2026, 12, 18, 9, 0))]),
        headers=UPLOAD_HEADERS,
    )
    assert_error(response, 413, "file_too_large")
    assert_unchanged(project, before)


def test_interrupted_upload_leaves_nothing(project, make_app):
    app = make_app()
    scope = scope_for(
        "POST",
        "/api/v1/instruments/win/files",
        query=b"name=data",
        headers={
            "X-Slab-Client": "1",
            "Content-Type": "application/vnd.apache.parquet",
        },
    )
    messages = [
        {"type": "http.request", "body": b"partial-bytes", "more_body": True},
        {"type": "http.disconnect"},
    ]

    async def receive():
        if messages:
            return messages.pop(0)
        return {"type": "http.disconnect"}

    async def run():
        sent = []

        async def send(message):
            sent.append(message)

        await app(scope, receive, send)
        return sent

    sent = asyncio.run(run())
    assert response_of(sent)[0] is None
    assert source_snapshot(project) == {}
    assert leftovers(project) == []


def test_leftover_from_killed_process_is_cleaned_at_next_upload(client, project):
    data = project / "data"
    stale_lock = data / ".upload-tmp-stale-lock"
    stale_lock.mkdir(parents=True)
    (stale_lock / "body.parquet").write_bytes(b"stale")
    (stale_lock / ".lock").write_bytes(b"")
    stale_plain = data / ".upload-tmp-stale-plain"
    stale_plain.mkdir()
    (stale_plain / "body.parquet").write_bytes(b"stale")
    response = client.post(
        "/api/v1/instruments/win/files",
        params={"name": "data"},
        content=parquet_bytes([row(datetime(2026, 12, 18, 9, 0))]),
        headers=UPLOAD_HEADERS,
    )
    assert response.status_code == 201, response.text
    assert not stale_lock.exists()
    assert not stale_plain.exists()
    assert leftovers(project) == []


def test_health_stays_quick_during_blocking_upload(project, make_app, monkeypatch):
    app = make_app()
    original = uploads.publish_upload
    entered = threading.Event()
    release = threading.Event()

    def slow_publish(session, size_bytes):
        entered.set()
        assert release.wait(10)
        return original(session, size_bytes)

    monkeypatch.setattr(uploads, "publish_upload", slow_publish)
    upload_scope = scope_for(
        "POST",
        "/api/v1/instruments/win/files",
        query=b"name=data",
        headers={
            "X-Slab-Client": "1",
            "Content-Type": "application/vnd.apache.parquet",
        },
    )
    health_scope = scope_for("GET", "/api/v1/health")
    body = parquet_bytes([row(datetime(2026, 12, 18, 9, 0))])

    async def receive_upload():
        return {"type": "http.request", "body": body, "more_body": False}

    async def receive_health():
        return {"type": "http.disconnect"}

    async def call(target_scope, receive):
        sent = []

        async def send(message):
            sent.append(message)

        await app(target_scope, receive, send)
        return sent

    async def scenario():
        upload_task = asyncio.create_task(call(upload_scope, receive_upload))
        assert await asyncio.to_thread(entered.wait, 10)
        begin = time.monotonic()
        health_messages = await call(health_scope, receive_health)
        elapsed = time.monotonic() - begin
        release.set()
        upload_messages = await upload_task
        return elapsed, health_messages, upload_messages

    elapsed, health_messages, upload_messages = asyncio.run(scenario())
    assert elapsed < 0.5
    health_status, health_body = response_of(health_messages)
    assert health_status == 200
    assert b'"status":"ok"' in health_body
    upload_status, upload_body = response_of(upload_messages)
    assert upload_status == 201, upload_body
