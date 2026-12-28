import importlib.metadata
import sys

from fastapi.testclient import TestClient

import strategy_lab.api.health as health_module

FIELDS = {
    "status": str,
    "version": str,
    "platform": str,
    "restart_required": bool,
}


def test_health_fields_and_types(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == set(FIELDS)
    for name, expected in FIELDS.items():
        assert type(payload[name]) is expected
    assert payload["status"] == "ok"
    assert payload["version"] == importlib.metadata.version("strategy-lab")
    assert payload["platform"] == (
        "windows" if sys.platform.startswith("win") else "linux"
    )
    assert payload["restart_required"] is False


def test_health_reports_code_change_on_disk(make_app, tmp_path):
    source = tmp_path / "src"
    (source / "pkg").mkdir(parents=True)
    (source / "pkg" / "module.py").write_text("value = 1\n", encoding="utf-8")
    app = make_app(src_root=source)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/health").json()["restart_required"] is False
        (source / "pkg" / "module.py").write_text("value = 20\n", encoding="utf-8")
        assert client.get("/api/v1/health").json()["restart_required"] is True
        (source / "pkg" / "module.py").write_text("value = 1\n", encoding="utf-8")
        assert client.get("/api/v1/health").json()["restart_required"] is False
        (source / "pkg" / "extra.py").write_text("value = 3\n", encoding="utf-8")
        assert client.get("/api/v1/health").json()["restart_required"] is True


def test_health_reuses_the_signature_until_files_change(
    make_app, tmp_path, monkeypatch
):
    source = tmp_path / "src"
    source.mkdir()
    (source / "module.py").write_text("value = 1\n", encoding="utf-8")
    calls = []
    original = health_module.code_signature

    def counted(root):
        calls.append(root)
        return original(root)

    monkeypatch.setattr(health_module, "code_signature", counted)
    app = make_app(src_root=source)
    assert len(calls) == 1
    with TestClient(app, base_url="http://127.0.0.1") as client:
        for _ in range(3):
            assert client.get("/api/v1/health").status_code == 200
        assert len(calls) == 1
        (source / "module.py").write_text("value = 20\n", encoding="utf-8")
        assert client.get("/api/v1/health").json()["restart_required"] is True
        assert len(calls) == 2
        for _ in range(3):
            assert client.get("/api/v1/health").status_code == 200
        assert len(calls) == 2


def test_openapi_stays_outside_the_base_path(client):
    root = client.get("/openapi.json")
    assert root.status_code == 200
    assert "/api/v1/health" in root.json()["paths"]
    assert "/api/v1/device" in root.json()["paths"]
    missing = client.get("/api/v1/openapi.json")
    assert missing.status_code == 404
    assert missing.json()["code"] == "route_not_found"


def test_fastapi_pages_are_disabled(client):
    for path in ("/docs", "/redoc", "/docs/oauth2-redirect"):
        response = client.get(path)
        assert response.status_code == 404
        assert response.json()["code"] == "route_not_found"


def test_line_ending_rewrite_keeps_restart_required_false(make_app, tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    path = source / "module.py"
    path.write_bytes(b"value = 1\n")
    app = make_app(src_root=source)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/health").json()["restart_required"] is False
        path.write_bytes(b"value = 1\r\n")
        assert client.get("/api/v1/health").json()["restart_required"] is False
        path.write_bytes(b"value = 1\n")
        assert client.get("/api/v1/health").json()["restart_required"] is False
