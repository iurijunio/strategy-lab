import pytest

WRITE_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}


def test_reset_fields_and_whole_file(client, project):
    client.patch(
        "/api/v1/config",
        params={"name": "device"},
        json={"changes": {"max_parallel_jobs": 4, "data_path": "storage"}},
        headers=WRITE_HEADERS,
    )
    path = project / "configs" / "device.json"
    response = client.post(
        "/api/v1/config/reset",
        params={"name": "device"},
        json={"fields": ["max_parallel_jobs"]},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"name", "fields"}
    assert type(payload["name"]) is str
    assert type(payload["fields"]) is dict
    for entry in payload["fields"].values():
        assert set(entry) == {"value", "origin", "description", "example"}
        assert type(entry["origin"]) is str and entry["origin"] in {"user", "factory"}
        assert type(entry["description"]) is str and entry["description"]
    assert payload["name"] == "device"
    assert payload["fields"]["max_parallel_jobs"]["value"] == 1
    assert payload["fields"]["max_parallel_jobs"]["origin"] == "factory"
    assert payload["fields"]["data_path"]["value"] == "storage"
    assert payload["fields"]["data_path"]["origin"] == "user"
    assert path.read_text(encoding="utf-8") == '{\n  "data_path": "storage"\n}\n'
    response = client.post(
        "/api/v1/config/reset",
        params={"name": "device"},
        json={},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["name"] == "device"
    assert not path.exists()
    assert all(entry["origin"] == "factory" for entry in payload["fields"].values())
    assert payload == client.get("/api/v1/config", params={"name": "device"}).json()


def test_reset_whole_instrument_without_factory_returns_empty_fields(client, project):
    source = project / "configs" / "defaults" / "instruments" / "win.json"
    target = project / "configs" / "instruments" / "beta.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    response = client.post(
        "/api/v1/config/reset",
        params={"name": "instruments/beta"},
        json={},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 200
    assert response.json() == {"name": "instruments/beta", "fields": {}}
    assert not target.exists()
    assert (
        client.get("/api/v1/config", params={"name": "instruments/beta"}).json()["code"]
        == "instrument_not_found"
    )
    assert (
        client.get("/api/v1/config/schema", params={"name": "instruments/beta"}).json()[
            "code"
        ]
        == "instrument_not_found"
    )


@pytest.mark.parametrize(
    "body",
    [
        {"fields": []},
        {"fields": None},
        {"fields": "max_parallel_jobs"},
        {"fields": [1]},
        {"fields": ["max_parallel_jobs", None]},
        {"field": ["max_parallel_jobs"]},
        {"fields": ["max_parallel_jobs"], "extra": 1},
        {"extra": 1},
        [],
    ],
)
def test_reset_refuses_empty_null_and_wrong_fields(client, project, snapshot, body):
    path = project / "configs" / "device.json"
    initial = b'{\n  "max_parallel_jobs": 4\n}\n'
    path.write_bytes(initial)
    before = snapshot(project)
    response = client.post(
        "/api/v1/config/reset",
        params={"name": "device"},
        json=body,
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    assert path.read_bytes() == initial
    assert snapshot(project) == before


def test_reset_last_user_field_deletes_user_file(client, project):
    user = project / "configs" / "device.json"
    response = client.patch(
        "/api/v1/config",
        params={"name": "device"},
        json={"changes": {"max_parallel_jobs": 4}},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 200
    assert user.exists()
    response = client.post(
        "/api/v1/config/reset",
        params={"name": "device"},
        json={"fields": ["max_parallel_jobs"]},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["fields"]["max_parallel_jobs"]["value"] == 1
    assert payload["fields"]["max_parallel_jobs"]["origin"] == "factory"
    assert not user.exists()
