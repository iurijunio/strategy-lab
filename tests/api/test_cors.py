import pytest
from fastapi.testclient import TestClient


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


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH", "DELETE"])
def test_preflight_answers_accepted_origin(make_app, method):
    calls = []
    app = make_app()
    add_write_routes(app, calls)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.options(
            "/api/v1/_test/write",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "Content-Type, X-Slab-Client",
            },
        )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    methods = {
        item.strip()
        for item in response.headers["access-control-allow-methods"].split(",")
    }
    assert {"GET", "POST", "PATCH", "DELETE"} <= methods
    assert "*" not in response.headers["access-control-allow-methods"]
    allowed_headers = {
        item.strip().lower()
        for item in response.headers["access-control-allow-headers"].split(",")
    }
    assert {"content-type", "x-slab-client"} <= allowed_headers
    assert "*" not in response.headers["access-control-allow-headers"]
    assert "access-control-allow-credentials" not in response.headers
    assert calls == []


def test_preflight_refuses_unknown_origin_and_bad_host(client):
    response = client.options(
        "/api/v1/_test/write",
        headers={
            "Origin": "http://evil.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type, X-Slab-Client",
        },
    )
    assert response.status_code == 403
    assert response.json()["code"] == "origin_refused"
    assert "access-control-allow-origin" not in response.headers
    bad_host = client.options(
        "/api/v1/_test/write",
        headers={
            "Host": "evil.com",
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert bad_host.status_code == 403
    assert bad_host.json()["code"] == "origin_refused"


def test_preflight_without_client_header_is_allowed(client):
    response = client.options(
        "/api/v1/_test/write",
        headers={
            "Origin": "http://127.0.0.1:3000",
            "Access-Control-Request-Method": "PATCH",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:3000"


def test_refused_host_error_has_cors_for_accepted_origin(client):
    response = client.get(
        "/api/v1/health",
        headers={"Host": "evil.com", "Origin": "http://localhost:5173"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "origin_refused"
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_internal_error_has_cors_for_accepted_origin(make_app):
    app = make_app()

    @app.get("/api/v1/_test/boom")
    def boom():
        raise RuntimeError("boom")

    with TestClient(
        app, base_url="http://127.0.0.1", raise_server_exceptions=False
    ) as client:
        response = client.get(
            "/api/v1/_test/boom",
            headers={"Origin": "http://localhost:5173"},
        )
    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
