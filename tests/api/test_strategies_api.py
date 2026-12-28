import hashlib
import json
from types import SimpleNamespace

import strategy_lab.strategies as strategy_registry
from trading_core.contracts.strategy import StrategyDeclaration

TOP_FIELDS = {"strategies": list}
STRATEGY_FIELDS = {
    "name": str,
    "label": str,
    "instruments": list,
    "parameters": list,
    "parameter_labels": dict,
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


def test_strategies_fields_and_types(client):
    response = client.get("/api/v1/strategies")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == set(TOP_FIELDS)
    assert type(payload["strategies"]) is list
    assert [item["name"] for item in payload["strategies"]] == ["channel_breakout"]
    item = payload["strategies"][0]
    assert set(item) == set(STRATEGY_FIELDS)
    for name, expected in STRATEGY_FIELDS.items():
        assert type(item[name]) is expected
    assert item == {
        "name": "channel_breakout",
        "label": "Rompimento de canal",
        "instruments": ["win"],
        "parameters": ["channel_period", "offset_ticks", "min_width_points"],
        "parameter_labels": {
            "channel_period": "Período do canal",
            "offset_ticks": "Folga do rompimento (ticks)",
            "min_width_points": "Amplitude mínima do canal (pontos)",
        },
    }
    assert list(item["parameter_labels"]) == item["parameters"]


def test_strategies_lists_instruments_with_ready_ranges_sorted(client, project):
    path = project / "configs" / "strategies" / "channel_breakout.json"
    (project / "configs" / "strategies").mkdir(parents=True, exist_ok=True)
    win_ranges = json.loads(
        (
            project / "configs" / "defaults" / "strategies" / "channel_breakout.json"
        ).read_text(encoding="utf-8")
    )["instruments"]["win"]
    path.write_text(
        json.dumps({"instruments": {"zeta": win_ranges, "alpha": win_ranges}}),
        encoding="utf-8",
    )
    payload = client.get("/api/v1/strategies").json()
    assert payload["strategies"][0]["instruments"] == ["alpha", "win", "zeta"]


def test_strategies_never_create_or_change_files(client, project):
    before = snapshot(project)
    assert client.get("/api/v1/strategies").status_code == 200
    assert snapshot(project) == before


def test_broken_user_file_is_reported_without_hiding_other_strategies(
    client, project, monkeypatch
):
    real = strategy_registry.get_declaration("channel_breakout")
    second = StrategyDeclaration(
        name="second_probe",
        label="Second probe",
        params=real.params,
        warmup=lambda values: 0,
    )
    monkeypatch.setattr(
        strategy_registry,
        "_modules",
        lambda: iter(
            [
                SimpleNamespace(declaration=real),
                SimpleNamespace(declaration=second),
            ]
        ),
    )
    win_ranges = json.loads(
        (
            project / "configs" / "defaults" / "strategies" / "channel_breakout.json"
        ).read_text(encoding="utf-8")
    )["instruments"]["win"]
    defaults = project / "configs" / "defaults" / "strategies"
    (defaults / "second_probe.json").write_text(
        json.dumps(
            {"exit_modes": ["no_signal_exit"], "instruments": {"win": win_ranges}}
        ),
        encoding="utf-8",
    )
    folder = project / "configs" / "strategies"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "channel_breakout.json").write_text("{", encoding="utf-8")
    response = client.get("/api/v1/strategies")
    assert response.status_code == 200
    strategies = {item["name"]: item for item in response.json()["strategies"]}
    assert set(strategies) == {"channel_breakout", "second_probe"}
    broken = strategies["channel_breakout"]
    assert broken["instruments"] == []
    assert broken["parameters"] == [
        "channel_period",
        "offset_ticks",
        "min_width_points",
    ]
    assert broken["error"] == "config_invalid_json"
    assert broken["label"] == "Rompimento de canal"
    assert list(broken["parameter_labels"]) == broken["parameters"]
    assert strategies["second_probe"]["label"] == "Second probe"
    assert strategies["second_probe"]["instruments"] == ["win"]
    assert "error" not in strategies["second_probe"]


def test_broken_strategy_value_reports_its_own_error_code(client, project):
    folder = project / "configs" / "strategies"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "channel_breakout.json").write_text(
        json.dumps({"exit_modes": ["bogus"]}), encoding="utf-8"
    )
    response = client.get("/api/v1/strategies")
    assert response.status_code == 200
    item = response.json()["strategies"][0]
    assert item["name"] == "channel_breakout"
    assert item["instruments"] == []
    assert item["error"] == "config_invalid_value"


def test_strategies_are_refused_for_bad_origin_or_host(client, project):
    before = snapshot(project)
    bad_origin = client.get(
        "/api/v1/strategies", headers={"Origin": "http://evil.example"}
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["code"] == "origin_refused"
    bad_host = client.get("/api/v1/strategies", headers={"Host": "evil.example"})
    assert bad_host.status_code == 403
    assert bad_host.json()["code"] == "origin_refused"
    assert snapshot(project) == before
