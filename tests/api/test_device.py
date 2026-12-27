import hashlib
import json

from strategy_lab.config.models import DeviceConfig
from strategy_lab.platform import hardware

TOP_FIELDS = {
    "data_path": str,
    "available_cores": int,
    "total_memory_mb": int,
    "device": dict,
}


def snapshot(root):
    files = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_file():
            files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
        elif path.is_dir():
            files[relative] = "dir"
    return files


def test_device_fields_and_types(client, project, monkeypatch):
    monkeypatch.setattr(hardware, "available_cores", lambda: 12)
    monkeypatch.setattr(hardware, "total_memory_bytes", lambda: 8 * 1024**3)
    response = client.get("/api/v1/device")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == set(TOP_FIELDS)
    for name, expected in TOP_FIELDS.items():
        assert type(payload[name]) is expected
    assert payload["data_path"] == str((project / "data").resolve())
    assert payload["available_cores"] == 12
    assert payload["total_memory_mb"] == 8192
    assert set(payload["device"]) == set(DeviceConfig.model_fields)
    for entry in payload["device"].values():
        assert set(entry) == {"value", "origin"}
        assert entry["origin"] in {"user", "factory"}
    assert payload["device"] == {
        "max_parallel_jobs": {"value": 1, "origin": "factory"},
        "max_memory_mb": {"value": 1024, "origin": "factory"},
        "data_path": {"value": "data", "origin": "factory"},
        "cores": {"value": 1, "origin": "factory"},
        "signal_cache_mb": {"value": 128, "origin": "factory"},
    }


def test_device_shows_user_values_and_origins(client, project):
    path = project / "configs" / "device.json"
    path.write_text(json.dumps({"cores": 3, "max_memory_mb": 2048}), encoding="utf-8")
    payload = client.get("/api/v1/device").json()
    assert payload["device"]["cores"] == {"value": 3, "origin": "user"}
    assert payload["device"]["max_memory_mb"] == {"value": 2048, "origin": "user"}
    assert payload["device"]["data_path"]["origin"] == "factory"


def test_get_endpoints_never_create_or_change_files(client, project):
    before = snapshot(project)
    for path in ("/api/v1/health", "/api/v1/device", "/openapi.json"):
        assert client.get(path).status_code == 200
    assert snapshot(project) == before
    assert not (project / "configs" / "device.json").exists()
    assert not (project / "data").exists()
