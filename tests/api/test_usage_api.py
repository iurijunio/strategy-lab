from fastapi.testclient import TestClient

from strategy_lab.api.app import create_app
from strategy_lab.platform import usage


def test_usage_has_project_and_device_and_writes_nothing(tmp_path):
    client = TestClient(create_app(tmp_path), base_url="http://127.0.0.1")
    response = client.get("/api/v1/usage")
    assert response.status_code == 200
    answer = response.json()
    assert set(answer) == {"project", "device"}
    assert set(answer["project"]) == {"memory_mb", "cpu_percent"}
    assert set(answer["device"]) == {"memory_mb", "total_memory_mb", "cpu_percent"}
    assert answer["project"]["memory_mb"] > 0
    assert answer["project"]["cpu_percent"] is None
    assert answer["device"]["cpu_percent"] is None
    assert 0 < answer["device"]["memory_mb"] <= answer["device"]["total_memory_mb"]
    assert list(tmp_path.iterdir()) == []


def test_usage_answers_when_the_system_denies_everything(tmp_path, monkeypatch):
    def denied(*_):
        raise PermissionError("denied")

    for name in ("virtual_memory", "process_iter", "cpu_times"):
        monkeypatch.setattr(usage.psutil, name, denied)
    client = TestClient(create_app(tmp_path), base_url="http://127.0.0.1")
    response = client.get("/api/v1/usage")
    assert response.status_code == 200
    assert response.json() == {
        "project": {"memory_mb": None, "cpu_percent": None},
        "device": {"memory_mb": None, "total_memory_mb": None, "cpu_percent": None},
    }
