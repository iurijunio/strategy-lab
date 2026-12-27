import pytest
from fastapi.testclient import TestClient

from strategy_lab.api.protection import host_allowed
from strategy_lab.errors import SlabError


def add_write_routes(app, calls):
    for method in ("POST", "PATCH", "DELETE"):

        def endpoint(method=method):
            calls.append(method)
            return {"method": method}

        app.add_api_route(
            "/api/v1/_test/write",
            endpoint,
            methods=[method],
            name=f"write_{method.lower()}",
        )

    @app.get("/api/v1/_test/read")
    def read(calls=calls):
        calls.append("GET")
        return {"read": True}


def headers_for_write(method="POST", origin=None, client="1"):
    headers = {}
    if origin is not None:
        headers["Origin"] = origin
    if method in {"POST", "PATCH"}:
        headers["Content-Type"] = "application/json"
    if client is not None:
        headers["X-Slab-Client"] = client
    return headers


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "localhost:8765",
        "LocalHost:80",
        "127.0.0.1",
        "127.0.0.1:8765",
        "192.168.15.3:8022",
        "[::1]",
        "[::1]:8765",
    ],
)
def test_host_header_accepts_localhost_and_ips(client, host):
    response = client.get("/api/v1/health", headers={"Host": host})
    assert response.status_code == 200


@pytest.mark.parametrize(
    "host",
    [
        "evil.com",
        "localhost.evil.com",
        "localhost.evil.com:8765",
        "localhost.",
        "localhost.:8765",
        "127.0.0.1.evil.com",
        "127.0.0.1.",
        "127.0.0.1.:8765",
        "localhost@evil.com",
        "::1",
        "[::1",
        "localhost:",
        "localhost:abc",
        "localhost:0",
        "localhost:080",
        "localhost:00",
        "localhost:70000",
        "localhost ",
        "   ",
        "127.0.0.1 ",
        " localhost",
        "[::1] ",
    ],
)
def test_host_header_refuses_other_names(client, host):
    response = client.get("/api/v1/health", headers={"Host": host})
    assert response.status_code == 403
    assert response.json()["code"] == "origin_refused"
    assert response.json()["message"] and response.json()["hint"]


def test_host_header_refuses_non_ascii_port_digits(client):
    response = client.get(
        "/api/v1/health",
        headers=[(b"Host", "localhost:８０".encode("utf-8"))],
    )
    assert response.status_code == 403
    assert response.json()["code"] == "origin_refused"
    assert host_allowed("localhost:８０") is False


@pytest.mark.parametrize(
    "path",
    ["/api/v1/health", "/api/v1/unknown", "/openapi.json"],
)
def test_host_and_origin_apply_to_every_route(client, path):
    bad_host = client.get(path, headers={"Host": "evil.com"})
    assert bad_host.status_code == 403
    assert bad_host.json()["code"] == "origin_refused"
    bad_origin = client.get(path, headers={"Origin": "http://localhost.evil.com"})
    assert bad_origin.status_code == 403
    assert bad_origin.json()["code"] == "origin_refused"
    good = client.get(path, headers={"Origin": "http://localhost:5173"})
    assert good.status_code in {200, 404}
    assert good.headers["access-control-allow-origin"] == "http://localhost:5173"


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost",
        "http://localhost:3000",
        "http://localhost:65535",
        "http://127.0.0.1",
        "http://127.0.0.1:8080",
    ],
)
def test_default_origins_are_accepted(client, origin):
    response = client.get("/api/v1/health", headers={"Origin": origin})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-origin"] != "*"
    assert "access-control-allow-credentials" not in response.headers
    assert response.headers["vary"] == "Origin"


@pytest.mark.parametrize(
    "origin",
    [
        "null",
        "file://",
        "http://localhost.evil.com",
        "http://localhost.evil.com:3000",
        "http://127.0.0.1.evil.com",
        "http://localhost@evil.com",
        "http://evil.com@localhost",
        "http://localhost:abc",
        "http://localhost:0",
        "http://localhost:70000",
        "http://localhost/",
        "http://localhost/path",
        "https://localhost",
        "https://127.0.0.1:3000",
        "http://evil.com",
        "HTTP://localhost",
    ],
)
def test_other_origins_are_refused_by_default(client, origin):
    response = client.get("/api/v1/health", headers={"Origin": origin})
    assert response.status_code == 403
    assert response.json()["code"] == "origin_refused"
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
def test_changing_methods_require_client_header(make_app, method):
    calls = []
    app = make_app()
    add_write_routes(app, calls)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        for client_value in (None, "", "0", "true", "2"):
            response = client.request(
                method,
                "/api/v1/_test/write",
                headers=headers_for_write(method=method, client=client_value),
                content="{}" if method != "DELETE" else None,
            )
            assert response.status_code == 403
            assert response.json()["code"] == "origin_refused"
        assert calls == []
        ok = client.request(
            method,
            "/api/v1/_test/write",
            headers=headers_for_write(method=method),
            content="{}" if method != "DELETE" else None,
        )
        assert ok.status_code == 200
        assert calls == [method]


@pytest.mark.parametrize("method", ["POST", "PATCH"])
@pytest.mark.parametrize(
    "content_type",
    [
        None,
        "text/plain",
        "application/x-www-form-urlencoded",
        "multipart/form-data",
        "",
    ],
)
def test_post_and_patch_require_json_content_type(make_app, method, content_type):
    calls = []
    app = make_app()
    add_write_routes(app, calls)
    headers = headers_for_write(method=method)
    headers.pop("Content-Type")
    if content_type is not None:
        headers["Content-Type"] = content_type
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.request(
            method, "/api/v1/_test/write", headers=headers, content="{}"
        )
    assert response.status_code == 400
    assert response.json()["code"] == "usage_error"
    assert calls == []


@pytest.mark.parametrize("method", ["POST", "PATCH"])
def test_json_content_type_with_charset_is_accepted(make_app, method):
    calls = []
    app = make_app()
    add_write_routes(app, calls)
    headers = headers_for_write(method=method)
    headers["Content-Type"] = "application/json; charset=utf-8"
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.request(
            method, "/api/v1/_test/write", headers=headers, content="{}"
        )
    assert response.status_code == 200
    assert calls == [method]


def test_refusal_happens_before_endpoint_and_error_has_cors(make_app):
    calls = []
    app = make_app()
    add_write_routes(app, calls)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        missing_header = client.post(
            "/api/v1/_test/write",
            headers={
                "Origin": "http://localhost:5173",
                "Content-Type": "application/json",
            },
            content="{}",
        )
        assert missing_header.status_code == 403
        assert missing_header.json()["code"] == "origin_refused"
        assert (
            missing_header.headers["access-control-allow-origin"]
            == "http://localhost:5173"
        )
        bad_type = client.post(
            "/api/v1/_test/write",
            headers={
                "Origin": "http://localhost:5173",
                "X-Slab-Client": "1",
                "Content-Type": "text/plain",
            },
            content="{}",
        )
        assert bad_type.status_code == 400
        assert bad_type.json()["code"] == "usage_error"
        assert (
            bad_type.headers["access-control-allow-origin"] == "http://localhost:5173"
        )
        invalid = client.get(
            "/api/v1/unknown",
            headers={"Origin": "http://127.0.0.1:3000"},
        )
        assert invalid.status_code == 404
        assert invalid.json()["code"] == "route_not_found"
        assert invalid.headers["access-control-allow-origin"] == "http://127.0.0.1:3000"
        wrong_method = client.post(
            "/api/v1/_test/read",
            headers={
                "Origin": "http://localhost:3000",
                "X-Slab-Client": "1",
                "Content-Type": "application/json",
            },
            json={},
        )
        assert wrong_method.status_code == 405
        assert (
            wrong_method.headers["access-control-allow-origin"]
            == "http://localhost:3000"
        )
        assert calls == []
