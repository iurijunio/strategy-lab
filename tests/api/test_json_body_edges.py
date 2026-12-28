import logging

import pytest
from fastapi.testclient import TestClient

from strategy_lab.errors import SlabError

WRITE_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}
ERROR_KEYS = {"code", "message", "hint", "field", "file", "line"}


def assert_usage_error(response):
    assert response.status_code == 400, response.text
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["message"] and payload["hint"]
    assert set(payload) <= ERROR_KEYS
    assert "detail" not in payload


def test_utf8_bom_is_refused_and_nothing_written(client, project, snapshot):
    before = snapshot(project)
    raw = b'\xef\xbb\xbf{"changes": {"max_parallel_jobs": 4}}'
    response = client.patch(
        "/api/v1/config",
        params={"name": "device"},
        content=raw,
        headers=WRITE_HEADERS,
    )
    assert_usage_error(response)
    assert snapshot(project) == before


def test_body_depth_limit_is_64_and_not_recursive():
    from strategy_lab.api.json_body import parse_json_body

    accepted = ("[" * 64 + "]" * 64).encode("utf-8")
    assert isinstance(parse_json_body(accepted), list)
    mixed = ("[" * 32 + '{"a": ' * 32 + "1" + "}" * 32 + "]" * 32).encode("utf-8")
    assert isinstance(parse_json_body(mixed), list)
    for raw in (
        ("[" * 65 + "]" * 65).encode("utf-8"),
        ("[" * 32 + '{"a": ' * 33 + "1" + "}" * 33 + "]" * 32).encode("utf-8"),
    ):
        with pytest.raises(SlabError) as info:
            parse_json_body(raw)
        assert info.value.code == "usage_error"
        assert info.value.message and info.value.hint


def test_strict_body_runs_for_get(client):
    response = client.request(
        "GET",
        "/api/v1/config",
        params={"name": "device"},
        content='{"a": 1, "a": 2}',
        headers={"Content-Type": "application/json"},
    )
    assert_usage_error(response)


def test_plus_json_content_type_is_validated(client):
    response = client.request(
        "GET",
        "/api/v1/config",
        params={"name": "device"},
        content='{"a": 1, "a": 2}',
        headers={"Content-Type": "application/vnd.slab+json"},
    )
    assert_usage_error(response)


@pytest.mark.parametrize(
    "content_type",
    ["APPLICATION/JSON", "application/json; charset=utf-8"],
)
def test_content_type_case_and_charset_are_handled(
    client, project, snapshot, content_type
):
    before = snapshot(project)
    raw = '{"changes": {"max_parallel_jobs": 4, "max_parallel_jobs": 8}}'
    response = client.patch(
        "/api/v1/config",
        params={"name": "device"},
        content=raw,
        headers={"X-Slab-Client": "1", "Content-Type": content_type},
    )
    assert_usage_error(response)
    assert snapshot(project) == before


def test_bad_origin_wins_over_bad_body(client):
    response = client.patch(
        "/api/v1/config",
        params={"name": "device"},
        content="{",
        headers={**WRITE_HEADERS, "Origin": "http://evil.example.com"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "origin_refused"


def test_json_body_middleware_ends_quietly_on_disconnect():
    import asyncio

    from strategy_lab.api.json_body import JSONBodyMiddleware

    called = []
    sent = []
    messages = [
        {"type": "http.request", "body": b'{"x":', "more_body": True},
        {"type": "http.disconnect"},
    ]

    async def app(scope, receive, send):
        called.append(True)

    async def receive():
        return messages.pop(0)

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "PATCH",
        "path": "/api/v1/config",
        "headers": [(b"content-type", b"application/json")],
    }
    asyncio.run(JSONBodyMiddleware(app)(scope, receive, send))
    assert called == []
    assert sent == []


def test_json_strings_do_not_count_toward_depth():
    import json

    from strategy_lab.api.json_body import parse_json_body

    value = '"' + "[" * 200 + '"\\' + "{" * 200 + "\\"
    raw = json.dumps({"s": value}).encode("utf-8")
    assert parse_json_body(raw) == {"s": value}
    plain = b'{"s": "' + b"[" * 200 + b'"}'
    assert parse_json_body(plain) == {"s": "[" * 200}


def test_non_json_body_and_missing_content_type_pass_through_untouched():
    import asyncio

    from strategy_lab.api.json_body import JSONBodyMiddleware

    for headers in ([], [(b"content-type", b"text/plain")]):
        messages = [
            {"type": "http.request", "body": b'{"broken": ', "more_body": False}
        ]
        sent = []
        seen = []

        async def receive():
            return messages.pop(0)

        async def send(message):
            sent.append(message)

        async def app(scope, inner_receive, inner_send):
            assert inner_receive is receive
            assert inner_send is send
            seen.append(await inner_receive())

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/x",
            "headers": headers,
        }
        asyncio.run(JSONBodyMiddleware(app)(scope, receive, send))
        assert seen == [
            {"type": "http.request", "body": b'{"broken": ', "more_body": False}
        ]
        assert sent == []


def test_middleware_exception_returns_internal_error_and_logs(
    make_app, monkeypatch, caplog
):
    import strategy_lab.api.json_body as json_body

    def explode(raw):
        raise RuntimeError("middleware secret 456")

    monkeypatch.setattr(json_body, "parse_json_body", explode)
    app = make_app()
    with caplog.at_level(logging.ERROR):
        with TestClient(
            app, base_url="http://127.0.0.1", raise_server_exceptions=False
        ) as client:
            response = client.patch(
                "/api/v1/config",
                params={"name": "device"},
                content='{"changes": {}}',
                headers=WRITE_HEADERS,
            )
            health = client.get("/api/v1/health")
    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert "middleware secret 456" not in response.text
    assert "Traceback" not in response.text
    assert health.status_code == 200
    assert any(
        "middleware secret 456" in record.getMessage() or record.exc_info
        for record in caplog.records
    )
