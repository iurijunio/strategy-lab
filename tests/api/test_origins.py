from fastapi.testclient import TestClient

import pytest


def test_allowed_origins_configuration_accepts_only_listed_origins(make_app):
    app = make_app(allowed_origins=["https://app.example.com", "http://localhost:3000"])
    with TestClient(app, base_url="http://127.0.0.1") as client:
        for origin in ("https://app.example.com", "http://localhost:3000"):
            response = client.get("/api/v1/health", headers={"Origin": origin})
            assert response.status_code == 200
            assert response.headers["access-control-allow-origin"] == origin
        refused = client.get(
            "/api/v1/health", headers={"Origin": "https://evil.example.com"}
        )
        assert refused.status_code == 403
        assert refused.json()["code"] == "origin_refused"


def test_multiple_origin_headers_are_refused(client):
    response = client.get(
        "/api/v1/health",
        headers=[
            ("Origin", "http://localhost:5173"),
            ("Origin", "http://127.0.0.1:3000"),
        ],
    )
    assert response.status_code == 403
    assert response.json()["code"] == "origin_refused"


@pytest.mark.parametrize("method", ["GET", "POST", "OPTIONS"])
def test_multiple_origin_refusal_has_no_cors_headers(client, method):
    headers = [
        ("Origin", "http://localhost:5173"),
        ("Origin", "http://127.0.0.1:3000"),
    ]
    if method == "POST":
        headers += [
            ("X-Slab-Client", "1"),
            ("Content-Type", "application/json"),
        ]
    if method == "OPTIONS":
        headers += [
            ("Access-Control-Request-Method", "POST"),
            ("Access-Control-Request-Headers", "Content-Type, X-Slab-Client"),
        ]
    response = client.request(
        method,
        "/api/v1/health",
        headers=headers,
        content="{}" if method == "POST" else None,
    )
    assert response.status_code == 403
    assert response.json()["code"] == "origin_refused"
    assert not any(
        name.lower().startswith("access-control-") for name in response.headers
    )


def test_put_without_client_header_is_refused(client):
    response = client.put(
        "/api/v1/_test/write",
        headers={"Content-Type": "application/json"},
        content="{}",
    )
    assert response.status_code == 403
    assert response.json()["code"] == "origin_refused"
