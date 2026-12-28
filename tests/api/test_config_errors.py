import json

import pytest
from fastapi.testclient import TestClient

from strategy_lab.config.load import load_config

WRITE_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("PATCH", "/api/v1/config?name=device", {"changes": {"max_parallel_jobs": 4}}),
        ("POST", "/api/v1/config/reset?name=device", {}),
    ],
)
def test_body_errors_use_usage_error_without_422_shape(client, method, path, body):
    good = client.request(method, path, json=body, headers=WRITE_HEADERS)
    assert good.status_code == 200
    cases = [
        (method, path, [], WRITE_HEADERS, True),
        (method, path, None, WRITE_HEADERS, True),
        (method, path, "{", WRITE_HEADERS, False),
        (method, path, "null", WRITE_HEADERS, False),
    ]
    if method == "PATCH":
        for bad in (
            {},
            {"changes": []},
            {"changes": {}, "extra": 1},
            {"extra": {}},
        ):
            cases.append((method, path, bad, WRITE_HEADERS, True))
    else:
        for bad in (
            {"fields": [], "extra": 1},
            {"fields": ["max_parallel_jobs"], "extra": 1},
        ):
            cases.append((method, path, bad, WRITE_HEADERS, True))
    for call_method, call_path, call_body, headers, as_json in cases:
        if as_json:
            response = client.request(
                call_method, call_path, json=call_body, headers=headers
            )
        else:
            response = client.request(
                call_method, call_path, content=call_body, headers=headers
            )
        assert response.status_code == 400, (call_path, call_body, response.text)
        payload = response.json()
        assert payload["code"] == "usage_error"
        assert payload["message"] and payload["hint"]
        assert "detail" not in payload


@pytest.mark.parametrize(
    "method,path",
    [
        ("PATCH", "/api/v1/config"),
        ("POST", "/api/v1/config/reset"),
    ],
)
def test_missing_body_uses_usage_error(client, method, path):
    response = client.request(
        method, path, params={"name": "device"}, headers=WRITE_HEADERS
    )
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("GET", "/api/v1/config", None),
        ("GET", "/api/v1/config/schema", None),
        ("PATCH", "/api/v1/config", {"changes": {"max_parallel_jobs": 4}}),
        ("POST", "/api/v1/config/reset", {}),
    ],
)
def test_missing_name_uses_usage_error(client, method, path, body):
    if method == "GET":
        response = client.get(path)
    else:
        response = client.request(method, path, json=body, headers=WRITE_HEADERS)
    assert response.status_code == 400
    answer = response.json()
    assert answer["code"] == "usage_error"
    assert answer["field"] == "name"
    assert answer["message"] and answer["hint"]
    assert "detail" not in answer


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("GET", "/api/v1/config", None),
        ("GET", "/api/v1/config/schema", None),
        ("PATCH", "/api/v1/config", {"changes": {"max_parallel_jobs": 4}}),
        ("POST", "/api/v1/config/reset", {}),
    ],
)
@pytest.mark.parametrize(
    "values",
    [("device", "device"), ("device", "instruments/win")],
)
def test_repeated_name_is_refused_without_changes(
    client, project, snapshot, method, path, body, values
):
    before = snapshot(project)
    params = [("name", values[0]), ("name", values[1])]
    if method == "GET":
        response = client.get(path, params=params)
    else:
        response = client.request(
            method, path, params=params, json=body, headers=WRITE_HEADERS
        )
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["field"] == "name"
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    assert snapshot(project) == before


def test_repeated_other_query_parameter_is_allowed(client):
    response = client.get(
        "/api/v1/config",
        params=[("name", "device"), ("extra", "1"), ("extra", "2")],
    )
    assert response.status_code == 200


@pytest.mark.parametrize("path", ["/api/v1/config", "/api/v1/config/schema"])
def test_get_config_requires_name(client, path):
    response = client.get(path)
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["field"] == "name"
    assert "detail" not in payload


def test_unknown_and_traversal_names_are_refused_without_changes(
    client, project, snapshot
):
    before = snapshot(project)
    names = [
        "storage",
        "instruments/../device",
        "instruments/../instruments/win",
        "../device",
        "../../outside",
        "device/../device",
        "instruments/win/..",
        "strategies/../device",
        "instruments/Alpha",
        "instruments/win\n",
    ]
    for name in names:
        response = client.get("/api/v1/config", params={"name": name})
        assert response.status_code == 404
        assert response.json()["code"] == "config_not_found"
        response = client.get("/api/v1/config/schema", params={"name": name})
        assert response.status_code == 404
        assert response.json()["code"] == "config_not_found"
        response = client.patch(
            "/api/v1/config",
            params={"name": name},
            json={"changes": {"max_parallel_jobs": 4}},
            headers=WRITE_HEADERS,
        )
        assert response.status_code == 404
        assert response.json()["code"] == "config_not_found"
        response = client.post(
            "/api/v1/config/reset",
            params={"name": name},
            json={},
            headers=WRITE_HEADERS,
        )
        assert response.status_code == 404
        assert response.json()["code"] == "config_not_found"
    assert snapshot(project) == before
    assert not (project / "configs" / "instruments" / ".device.lock").exists()


def test_missing_instrument_answers_instrument_not_found(client, project, snapshot):
    before = snapshot(project)
    name = "instruments/missing"
    assert client.get("/api/v1/config", params={"name": name}).json()["code"] == (
        "instrument_not_found"
    )
    assert (
        client.get("/api/v1/config/schema", params={"name": name}).json()["code"]
        == "instrument_not_found"
    )
    patch = client.patch(
        "/api/v1/config",
        params={"name": name},
        json={"changes": {"holdout_months": 2}},
        headers=WRITE_HEADERS,
    )
    assert patch.status_code == 404
    assert patch.json()["code"] == "instrument_not_found"
    reset = client.post(
        "/api/v1/config/reset",
        params={"name": name},
        json={},
        headers=WRITE_HEADERS,
    )
    assert reset.status_code == 404
    assert reset.json()["code"] == "instrument_not_found"
    assert snapshot(project) == before


def test_get_config_endpoints_never_create_or_change_files(client, project, snapshot):
    before = snapshot(project)
    for path in (
        "/api/v1/configs",
        "/api/v1/config?name=device",
        "/api/v1/config?name=instruments/win",
        "/api/v1/config?name=strategies/channel_breakout",
        "/api/v1/config/schema?name=device",
        "/api/v1/config/schema?name=instruments/win",
        "/api/v1/config/schema?name=strategies/channel_breakout",
    ):
        assert client.get(path).status_code == 200
    assert snapshot(project) == before
    assert not (project / "configs" / "device.json").exists()
    assert not (project / "configs" / "instruments").exists()
    assert not (project / "data").exists()


def test_api_config_change_applies_only_after_reopening(make_app, project):
    app = make_app()
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.patch(
            "/api/v1/config",
            params={"name": "api"},
            json={
                "changes": {
                    "port": 9000,
                    "allowed_origins": ["https://frontend.example"],
                }
            },
            headers=WRITE_HEADERS,
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["fields"]["port"]["value"] == 9000
        assert payload["fields"]["allowed_origins"]["value"] == [
            "https://frontend.example"
        ]
        old = client.get(
            "/api/v1/health",
            headers={"Origin": "https://frontend.example"},
        )
        assert old.status_code == 403
        assert old.json()["code"] == "origin_refused"
    loaded = load_config(project, "api")
    assert loaded.model.allowed_origins == ["https://frontend.example"]
    reopened = make_app(allowed_origins=loaded.model.allowed_origins)
    with TestClient(reopened, base_url="http://127.0.0.1") as client:
        allowed = client.get(
            "/api/v1/health",
            headers={"Origin": "https://frontend.example"},
        )
        assert allowed.status_code == 200
        assert (
            allowed.headers["access-control-allow-origin"] == "https://frontend.example"
        )
        invalid = client.patch(
            "/api/v1/config",
            params={"name": "api"},
            json={"changes": {"host": "example.com"}},
            headers=WRITE_HEADERS,
        )
        assert invalid.status_code == 400
        assert invalid.json()["code"] == "config_invalid_value"
        assert invalid.json()["field"] == "host"
        data = json.loads(
            (project / "configs" / "api.json").read_text(encoding="utf-8")
        )
        assert data == {
            "port": 9000,
            "allowed_origins": ["https://frontend.example"],
        }
