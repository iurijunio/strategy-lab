import logging

import pytest
from fastapi.testclient import TestClient

from strategy_lab.errors import SlabError

STATUSES = {
    "usage_error": 400,
    "config_unknown_field": 400,
    "config_invalid_value": 400,
    "config_invalid_json": 400,
    "config_duplicate_field": 400,
    "strategy_invalid": 400,
    "origin_refused": 403,
    "task_not_found": 404,
    "line_not_found": 404,
    "family_not_found": 404,
    "operation_not_found": 404,
    "config_not_found": 404,
    "instrument_not_found": 404,
    "strategy_not_found": 404,
    "candles_not_found": 404,
    "round_file_not_found": 404,
    "task_state_invalid": 409,
    "round_not_finished": 409,
    "code_changed": 409,
    "candles_in_use": 409,
    "instrument_in_use": 409,
    "confirmation_required": 409,
    "device_config_busy": 409,
    "worker_running": 409,
    "internal_error": 500,
    "worker_start_failed": 500,
    "round_file_corrupted": 500,
    "route_not_found": 404,
    "method_not_allowed": 405,
    "api_port_in_use": 500,
    "query_memory_limit": 500,
    "wait_timeout": 500,
    "round_format_unsupported": 500,
    "schema_invalid": 500,
    "schema_unsupported": 500,
    "wal_unavailable": 500,
    "sqlite_unsupported": 500,
    "data_path_unusable": 500,
    "candles_corrupted": 500,
    "holdout_unavailable": 500,
    "unknown_future_code": 500,
}


def add_test_routes(app):
    @app.get("/api/v1/_test/error/{code}")
    def fail(code: str):
        raise SlabError(
            code,
            "Problem.",
            "Fix the request.",
            field="name",
            file="configs/x.json",
            line=7,
            details={"task_id": 42},
        )

    @app.get("/api/v1/_test/boom")
    def boom():
        raise RuntimeError("secret detail 123")

    @app.get("/api/v1/_test/validate")
    def validate(count: int):
        return {"count": count}

    @app.post("/api/v1/_test/body")
    def body(payload: dict):
        return payload

    @app.post("/api/v1/_test/write")
    def write():
        return {"saved": True}


@pytest.mark.parametrize("code,status", sorted(STATUSES.items()))
def test_slab_error_statuses_and_json_shape(make_app, code, status):
    app = make_app()
    add_test_routes(app)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.get(f"/api/v1/_test/error/{code}")
    assert response.status_code == status
    payload = response.json()
    assert payload["code"] == code
    assert payload["message"] and payload["hint"]
    assert payload["field"] == "name"
    assert payload["file"] == "configs/x.json"
    assert payload["line"] == 7
    assert payload["task_id"] == 42
    assert set(payload) == {
        "code",
        "message",
        "hint",
        "field",
        "file",
        "line",
        "task_id",
    }


def test_slab_error_without_detail_fields_omits_them(make_app):
    app = make_app()

    @app.get("/api/v1/_test/simple")
    def simple():
        raise SlabError("task_not_found", "Task 9 does not exist.", "Run list.")

    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.get("/api/v1/_test/simple")
    assert response.status_code == 404
    assert response.json() == {
        "code": "task_not_found",
        "message": "Task 9 does not exist.",
        "hint": "Run list.",
    }


def test_validation_error_uses_contract_format(make_app):
    app = make_app()
    add_test_routes(app)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.get("/api/v1/_test/validate", params={"count": "abc"})
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["field"] == "count"
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload


def test_invalid_json_uses_contract_format(make_app):
    app = make_app()
    add_test_routes(app)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.post(
            "/api/v1/_test/body",
            content="{",
            headers={
                "X-Slab-Client": "1",
                "Content-Type": "application/json",
            },
        )
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload


def test_unknown_route_and_wrong_method_use_contract_format(make_app):
    app = make_app()
    with TestClient(app, base_url="http://127.0.0.1") as client:
        missing = client.get("/api/v1/does-not-exist")
        wrong_method = client.post(
            "/api/v1/health",
            json={},
            headers={"X-Slab-Client": "1"},
        )
    assert missing.status_code == 404
    assert missing.json()["code"] == "route_not_found"
    assert missing.json()["message"] and missing.json()["hint"]
    assert "detail" not in missing.json()
    assert wrong_method.status_code == 405
    assert wrong_method.json()["code"] == "method_not_allowed"
    assert wrong_method.json()["message"] and wrong_method.json()["hint"]
    assert "detail" not in wrong_method.json()


def test_unexpected_exception_is_internal_error_and_is_logged(make_app, caplog):
    app = make_app()
    add_test_routes(app)
    with caplog.at_level(logging.ERROR):
        with TestClient(
            app, base_url="http://127.0.0.1", raise_server_exceptions=False
        ) as client:
            response = client.get("/api/v1/_test/boom")
    assert response.status_code == 500
    payload = response.json()
    assert payload["code"] == "internal_error"
    assert payload["message"] and payload["hint"]
    assert "secret detail" not in response.text
    assert "Traceback" not in response.text
    assert any(
        "secret detail 123" in record.getMessage() or record.exc_info
        for record in caplog.records
    )
