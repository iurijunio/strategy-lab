import json

from strategy_lab.config.models import DeviceConfig

WRITE_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}

CONFIG_RESPONSE_FIELDS = {"name": str, "fields": dict}
FIELD_ENTRY_KEYS = {"value", "origin", "description", "example"}
DEVICE_FIELD_TYPES = {
    "max_parallel_jobs": int,
    "max_memory_mb": int,
    "data_path": str,
    "cores": int,
    "signal_cache_mb": int,
}
DEVICE_VALUES = {
    "max_parallel_jobs": 1,
    "max_memory_mb": 1024,
    "data_path": "data",
    "cores": 1,
    "signal_cache_mb": 128,
}
SCHEMA_FIELDS = {
    "title": str,
    "type": str,
    "properties": dict,
    "required": list,
    "additionalProperties": bool,
}


def assert_config_response(payload, name):
    assert set(payload) == set(CONFIG_RESPONSE_FIELDS)
    assert type(payload["name"]) is str and payload["name"] == name
    assert type(payload["fields"]) is dict
    for entry in payload["fields"].values():
        assert set(entry) == FIELD_ENTRY_KEYS
        assert type(entry["origin"]) is str
        assert entry["origin"] in {"user", "factory"}
        assert type(entry["description"]) is str
        assert entry["description"]


def test_list_configs_fields_types_and_paths(client):
    response = client.get("/api/v1/configs")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"configs"}
    assert type(payload["configs"]) is list
    names = [
        "api",
        "device",
        "import",
        "instruments/win",
        "search",
        "strategies/channel_breakout",
    ]
    assert [item["name"] for item in payload["configs"]] == names
    for item in payload["configs"]:
        assert set(item) == {
            "name",
            "factory_file",
            "user_file",
            "user_file_exists",
        }
        assert type(item["name"]) is str
        assert type(item["factory_file"]) is str
        assert type(item["user_file"]) is str
        assert type(item["user_file_exists"]) is bool
        assert item["factory_file"] == f"configs/defaults/{item['name']}.json"
        assert item["user_file"] == f"configs/{item['name']}.json"
        assert "\\" not in item["factory_file"]
        assert "\\" not in item["user_file"]
        assert item["user_file_exists"] is False
        assert not item["factory_file"].startswith("/")


def test_list_configs_user_only_instrument_has_null_factory_file(client, project):
    source = project / "configs" / "defaults" / "instruments" / "win.json"
    target = project / "configs" / "instruments" / "beta.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    payload = client.get("/api/v1/configs").json()
    beta = next(
        item for item in payload["configs"] if item["name"] == "instruments/beta"
    )
    assert beta == {
        "name": "instruments/beta",
        "factory_file": None,
        "user_file": "configs/instruments/beta.json",
        "user_file_exists": True,
    }


def test_get_config_fields_types_and_values(client):
    response = client.get("/api/v1/config", params={"name": "device"})
    assert response.status_code == 200
    payload = response.json()
    assert_config_response(payload, "device")
    assert set(payload["fields"]) == set(DEVICE_FIELD_TYPES)
    for name, expected_type in DEVICE_FIELD_TYPES.items():
        entry = payload["fields"][name]
        info = DeviceConfig.model_fields[name]
        assert type(entry["value"]) is expected_type
        assert entry["value"] == DEVICE_VALUES[name]
        assert entry["origin"] == "factory"
        assert entry["description"] == info.description
        assert entry["example"] == info.examples[0]
        assert type(entry["example"]) is expected_type
    response = client.get("/api/v1/config", params={"name": "instruments/win"})
    assert response.status_code == 200
    payload = response.json()
    assert_config_response(payload, "instruments/win")
    assert type(payload["fields"]["timeframes"]["value"]) is list
    assert type(payload["fields"]["stop_points"]["value"]) is dict
    assert type(payload["fields"]["slippage_ticks"]["value"]) is int
    response = client.get(
        "/api/v1/config", params={"name": "strategies/channel_breakout"}
    )
    assert response.status_code == 200
    payload = response.json()
    assert_config_response(payload, "strategies/channel_breakout")
    assert type(payload["fields"]["instruments"]["value"]) is dict
    assert type(payload["fields"]["exit_modes"]["value"]) is list


def test_get_schema_fields_and_types(client):
    response = client.get("/api/v1/config/schema", params={"name": "device"})
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == set(SCHEMA_FIELDS)
    for name, expected in SCHEMA_FIELDS.items():
        assert type(payload[name]) is expected
    assert payload["type"] == "object"
    assert payload["additionalProperties"] is False
    assert set(payload["properties"]) == set(DEVICE_FIELD_TYPES)
    assert set(payload["required"]) == set(DEVICE_FIELD_TYPES)
    for name, prop in payload["properties"].items():
        assert type(prop) is dict
        assert type(prop["type"]) is str
        assert type(prop["description"]) is str
        assert type(prop["examples"]) is list
        assert DeviceConfig.model_fields[name].description == prop["description"]
    response = client.get("/api/v1/config/schema", params={"name": "instruments/win"})
    assert response.status_code == 200
    payload = response.json()
    assert "$defs" in payload
    assert type(payload["$defs"]) is dict
    assert "timeframes" in payload["properties"]
    assert "stop_points" in payload["properties"]


def test_patch_replaces_whole_fields_and_returns_details(client, project):
    response = client.patch(
        "/api/v1/config",
        params={"name": "device"},
        json={"changes": {"max_parallel_jobs": 4, "data_path": "storage"}},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 200
    payload = response.json()
    assert_config_response(payload, "device")
    entry = payload["fields"]["max_parallel_jobs"]
    assert type(entry["value"]) is int and entry["value"] == 4
    assert entry["origin"] == "user"
    entry = payload["fields"]["data_path"]
    assert type(entry["value"]) is str and entry["value"] == "storage"
    assert entry["origin"] == "user"
    assert payload["fields"]["max_memory_mb"]["value"] == 1024
    assert payload["fields"]["max_memory_mb"]["origin"] == "factory"
    assert (project / "configs" / "device.json").read_text(encoding="utf-8") == (
        '{\n  "max_parallel_jobs": 4,\n  "data_path": "storage"\n}\n'
    )
    response = client.patch(
        "/api/v1/config",
        params={"name": "instruments/win"},
        json={"changes": {"timeframes": ["M5", "15"], "slippage_ticks": 2}},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 400
    response = client.patch(
        "/api/v1/config",
        params={"name": "instruments/win"},
        json={"changes": {"timeframes": ["M5", "M15"], "slippage_ticks": 2}},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 200
    payload = response.json()
    assert_config_response(payload, "instruments/win")
    entry = payload["fields"]["timeframes"]
    assert type(entry["value"]) is list
    assert entry["value"] == ["M5", "M15"]
    assert entry["origin"] == "user"
    entry = payload["fields"]["slippage_ticks"]
    assert type(entry["value"]) is int
    assert entry["value"] == 2
    assert entry["origin"] == "user"
    data = json.loads(
        (project / "configs" / "instruments" / "win.json").read_text(encoding="utf-8")
    )
    assert data == {"timeframes": ["M5", "M15"], "slippage_ticks": 2}
    current = client.get(
        "/api/v1/config", params={"name": "strategies/channel_breakout"}
    ).json()
    instruments = current["fields"]["instruments"]["value"]
    instruments["win"]["offset_ticks"]["default"]["to"] = 7
    response = client.patch(
        "/api/v1/config",
        params={"name": "strategies/channel_breakout"},
        json={"changes": {"instruments": instruments}},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 200
    payload = response.json()
    assert_config_response(payload, "strategies/channel_breakout")
    entry = payload["fields"]["instruments"]
    assert type(entry["value"]) is dict
    assert entry["value"] == instruments
    assert entry["origin"] == "user"
    data = json.loads(
        (project / "configs" / "strategies" / "channel_breakout.json").read_text(
            encoding="utf-8"
        )
    )
    assert data == {"instruments": instruments}


def test_patch_empty_changes_does_not_write_or_create_files(client, project, snapshot):
    before = snapshot(project)
    response = client.patch(
        "/api/v1/config",
        params={"name": "device"},
        json={"changes": {}},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 200
    assert_config_response(response.json(), "device")
    assert (
        response.json()
        == client.get("/api/v1/config", params={"name": "device"}).json()
    )
    assert snapshot(project) == before
    assert not (project / "configs" / "device.json").exists()
    assert not (project / "configs" / "instruments" / ".device.lock").exists()


def test_refused_patch_keeps_json_types_and_file_bytes(client, project):
    path = project / "configs" / "device.json"
    initial = b'{\n  "max_parallel_jobs": 4\n}\n'
    path.write_bytes(initial)
    cases = [
        ({"max_parallel_jobs": "4"}, "config_invalid_value", "max_parallel_jobs"),
        ({"max_parallel_jobs": True}, "config_invalid_value", "max_parallel_jobs"),
        ({"max_parallel_jobs": 4.0}, "config_invalid_value", "max_parallel_jobs"),
        (
            {"max_parallel_jobs": 8, "max_memory_mb": 0},
            "config_invalid_value",
            "max_memory_mb",
        ),
        (
            {"max_parallel_jobs": 8, "threads": 1},
            "config_unknown_field",
            "threads",
        ),
    ]
    for changes, code, field in cases:
        response = client.patch(
            "/api/v1/config",
            params={"name": "device"},
            json={"changes": changes},
            headers=WRITE_HEADERS,
        )
        assert response.status_code == 400
        payload = response.json()
        assert payload["code"] == code
        assert payload["field"] == field
        assert payload["file"] == "configs/device.json"
        assert payload["message"] and payload["hint"]
        assert "detail" not in payload
        assert path.read_bytes() == initial
        assert list((project / "configs").rglob("*.tmp")) == []
