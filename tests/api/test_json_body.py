import pytest
from fastapi.testclient import TestClient

WRITE_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}
ERROR_KEYS = {"code", "message", "hint", "field", "file", "line"}


def assert_usage_error(response):
    assert response.status_code == 400, response.text
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["message"] and payload["hint"]
    assert set(payload) <= ERROR_KEYS
    assert "detail" not in payload


@pytest.mark.parametrize(
    "method,name,raw",
    [
        (
            "PATCH",
            "device",
            '{"changes": {"max_parallel_jobs": 4, "max_parallel_jobs": 8}}',
        ),
        (
            "PATCH",
            "device",
            '{"changes": {"max_parallel_jobs": 4}, "changes": {"data_path": "storage"}}',
        ),
        (
            "PATCH",
            "search",
            '{"changes": {"stop_percent": {"from": 0.08, "from": 0.1, "to": 1.0, "step": "25%"}}}',
        ),
        (
            "POST",
            "device",
            '{"fields": ["max_parallel_jobs"], "fields": ["data_path"]}',
        ),
        (
            "POST",
            "device",
            '{"fields": ["max_parallel_jobs"], "fields": ["max_parallel_jobs"]}',
        ),
    ],
)
def test_duplicate_json_keys_are_refused_and_nothing_written(
    client, project, snapshot, method, name, raw
):
    path = "/api/v1/config" if method == "PATCH" else "/api/v1/config/reset"
    user = project / "configs" / "device.json"
    user.write_bytes(b'{\n  "max_parallel_jobs": 4\n}\n')
    before = snapshot(project)
    response = client.request(
        method,
        path,
        params={"name": name},
        content=raw,
        headers=WRITE_HEADERS,
    )
    assert_usage_error(response)
    assert snapshot(project) == before
    assert user.read_bytes() == b'{\n  "max_parallel_jobs": 4\n}\n'


@pytest.mark.parametrize(
    "method,name,raw",
    [
        ("PATCH", "device", '{"changes": {"max_parallel_jobs": NaN}}'),
        ("PATCH", "device", '{"changes": {"max_parallel_jobs": Infinity}}'),
        ("PATCH", "device", '{"changes": {"max_parallel_jobs": -Infinity}}'),
        (
            "PATCH",
            "search",
            '{"changes": {"stop_percent": {"from": NaN, "to": 1.0, "step": "25%"}}}',
        ),
        ("POST", "device", '{"fields": ["max_parallel_jobs"], "x": NaN}'),
    ],
)
def test_json_constants_are_refused_and_nothing_written(
    client, project, snapshot, method, name, raw
):
    path = "/api/v1/config" if method == "PATCH" else "/api/v1/config/reset"
    before = snapshot(project)
    response = client.request(
        method,
        path,
        params={"name": name},
        content=raw,
        headers=WRITE_HEADERS,
    )
    assert_usage_error(response)
    assert snapshot(project) == before


@pytest.mark.parametrize(
    "content",
    [
        b'{"changes": {"data_path": "\xff"}}',
        b"\xff\xfe{}",
    ],
)
def test_invalid_utf8_body_is_refused_and_nothing_written(
    client, project, snapshot, content
):
    before = snapshot(project)
    response = client.patch(
        "/api/v1/config",
        params={"name": "device"},
        content=content,
        headers=WRITE_HEADERS,
    )
    assert_usage_error(response)
    assert snapshot(project) == before


@pytest.mark.parametrize(
    "raw",
    [
        '{"changes": ' + "[" * 20000 + "]" * 20000 + "}",
        "[" * 20000 + "]" * 20000,
    ],
)
def test_deeply_nested_json_is_refused_and_nothing_written(
    client, project, snapshot, raw
):
    before = snapshot(project)
    response = client.patch(
        "/api/v1/config",
        params={"name": "device"},
        content=raw,
        headers=WRITE_HEADERS,
    )
    assert_usage_error(response)
    assert snapshot(project) == before


@pytest.mark.parametrize(
    "method,path,raw,field",
    [
        (
            "PATCH",
            "/api/v1/config?name=device",
            r'{"changes": {"data_path": "a\ud800"}}',
            "changes.data_path",
        ),
        (
            "PATCH",
            "/api/v1/config?name=search",
            r'{"changes": {"directions": ["long", "\udfff"]}}',
            "changes.directions.1",
        ),
        (
            "PATCH",
            "/api/v1/config?name=device",
            r'{"changes": {"é\ud800": 1}}',
            "changes.é\\ud800",
        ),
        (
            "POST",
            "/api/v1/searches",
            r'{"strategy": "\ud800", "instrument": "win"}',
            "strategy",
        ),
        (
            "POST",
            "/api/v1/searches",
            r'{"strategy": "channel_breakout", "instrument": "win",'
            r' "changes": {"search": {"directions": ["\ud800"]}}}',
            "changes.search.directions.0",
        ),
    ],
)
def test_text_that_is_not_unicode_is_refused_and_nothing_written(
    client, project, snapshot, method, path, raw, field
):
    before = snapshot(project)
    response = client.request(
        method, path, content=raw.encode("utf-8"), headers=WRITE_HEADERS
    )
    assert_usage_error(response)
    assert response.json()["field"] == field
    assert snapshot(project) == before


def test_any_json_route_gets_strict_body(make_app):
    app = make_app()
    calls = []

    @app.post("/api/v1/_test/body")
    def body(payload: dict):
        calls.append(payload)
        return payload

    with TestClient(app, base_url="http://127.0.0.1") as client:
        duplicate = client.post(
            "/api/v1/_test/body",
            content='{"a": 1, "a": 2}',
            headers=WRITE_HEADERS,
        )
        assert_usage_error(duplicate)
        constant = client.post(
            "/api/v1/_test/body",
            content='{"a": NaN}',
            headers=WRITE_HEADERS,
        )
        assert_usage_error(constant)
        assert calls == []
        valid = client.post(
            "/api/v1/_test/body",
            json={"a": 1},
            headers=WRITE_HEADERS,
        )
        assert valid.status_code == 200
        assert valid.json() == {"a": 1}
        assert calls == [{"a": 1}]


def test_openapi_keeps_describing_config_bodies(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    document = response.json()
    schemas = document["components"]["schemas"]
    assert "changes" in schemas["ConfigPatchBody"]["properties"]
    assert "fields" in schemas["ConfigResetBody"]["properties"]
    assert "/api/v1/config" in document["paths"]
    assert "/api/v1/config/reset" in document["paths"]
