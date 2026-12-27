import json
from pathlib import Path

from strategy_lab.config.paths import factory_path, project_root

DEVICE = {
    "max_parallel_jobs": 1,
    "max_memory_mb": 1024,
    "data_path": "data",
    "cores": 1,
    "signal_cache_mb": 128,
}
STRATEGY_NAME = "strategies/channel_breakout"
USER_FILE = "configs/strategies/channel_breakout.json"
BAD_RANGE = {"from": 500, "to": 100, "step": "10%", "test_zero": False}
GOOD_RANGE = {"from": 10, "to": 500, "step": "10%", "test_zero": False}


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, bytes):
        path.write_bytes(value)
    elif isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


def make_project(tmp_path: Path, beta: bool = False) -> Path:
    root = tmp_path / "project"
    defaults = root / "configs" / "defaults"
    write_json(defaults / "device.json", DEVICE)
    write_json(defaults / "import.json", {"source_path": "data/source"})
    for name in ("search", STRATEGY_NAME, "instruments/win"):
        source = factory_path(project_root(), name)
        write_json(defaults / f"{name}.json", source.read_text(encoding="utf-8"))
    if beta:
        window = (factory_path(project_root(), "instruments/win")).read_text(
            encoding="utf-8"
        )
        write_json(defaults / "instruments" / "beta.json", window)
    return root


def test_list_includes_search_and_strategy_files(tmp_path, run):
    root = make_project(tmp_path)
    code, out, err = run(["config", "list"], root)
    assert code == 0 and err == ""
    names = [item["name"] for item in json.loads(out)["configs"]]
    assert names == [
        "api",
        "device",
        "import",
        "instruments/win",
        "search",
        STRATEGY_NAME,
    ]


def test_show_new_configs_serializes_ranges_and_origins(tmp_path, run):
    root = make_project(tmp_path)
    code, out, err = run(["config", "show", "search"], root)
    assert code == 0 and err == ""
    payload = json.loads(out)
    entry = payload["fields"]["stop_percent"]
    assert entry["value"] == {"from": 0.08, "to": 1.0, "step": "25%"}
    assert entry["origin"] == "factory"
    assert payload["fields"]["batch_size"]["value"] == 216
    code, out, err = run(["config", "show", STRATEGY_NAME], root)
    assert code == 0 and err == ""
    payload = json.loads(out)
    win = payload["fields"]["instruments"]["value"]["win"]
    assert win["channel_period"]["M1"] == {
        "from": 5,
        "to": 2000,
        "step": "10%",
        "test_zero": False,
    }
    assert payload["fields"]["instruments"]["origin"] == "factory"
    assert payload["fields"]["exit_modes"]["value"] == [
        "opposite_signal",
        "no_signal_exit",
        "reverse",
    ]
    code, out, err = run(["config", "show", "instruments/win"], root)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["fields"]["first_entry_time"]["value"] == "09:00"
    assert payload["fields"]["stop_points"]["value"] == {
        "default": {"from": 100, "to": 1400, "step": "25%"}
    }
    assert payload["fields"]["stop_points"]["origin"] == "factory"


def test_schema_covers_new_configs(tmp_path, run):
    root = make_project(tmp_path)
    code, out, err = run(["config", "schema", "search"], root)
    assert code == 0 and err == ""
    payload = json.loads(out)
    for field in ("stop_percent", "target_multiple", "batch_size", "seed_min_fr"):
        assert payload["properties"][field]["description"]
        assert payload["properties"][field]["examples"]
    code, out, err = run(["config", "schema", STRATEGY_NAME], root)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert set(payload["properties"]) == {
        "exit_modes",
        "instruments",
        "main_parameters",
    }
    code, out, err = run(["config", "schema", "instruments/win"], root)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert "stop_points" in payload["properties"]
    assert payload["properties"]["first_entry_time"]["description"]


def test_show_without_user_file_does_not_write(tmp_path, run):
    root = make_project(tmp_path)
    for name in ("search", STRATEGY_NAME, "instruments/win"):
        code, out, err = run(["config", "show", name], root)
        assert code == 0 and err == ""
    assert not (root / "configs" / "search.json").exists()
    assert not (root / "configs" / "strategies").exists()


def test_set_and_reset_dotted_path_from_cli(tmp_path, run):
    root = make_project(tmp_path)
    code, out, err = run(
        [
            "config",
            "set",
            STRATEGY_NAME,
            "instruments.win.channel_period.M1",
            json.dumps(GOOD_RANGE),
        ],
        root,
    )
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["fields"]["instruments"]["origin"] == "user"
    m1 = payload["fields"]["instruments"]["value"]["win"]["channel_period"]["M1"]
    assert m1 == GOOD_RANGE
    data = json.loads((root / USER_FILE).read_text(encoding="utf-8"))
    assert data == {"instruments": {"win": {"channel_period": {"M1": GOOD_RANGE}}}}
    code, out, err = run(
        ["config", "reset", STRATEGY_NAME, "instruments.win.channel_period.M1"],
        root,
    )
    assert code == 0 and err == ""
    payload = json.loads(out)
    m1 = payload["fields"]["instruments"]["value"]["win"]["channel_period"]["M1"]
    assert m1["to"] == 2000
    assert not (root / USER_FILE).exists()


def test_refused_dotted_set_leaves_bytes_identical(tmp_path, run):
    root = make_project(tmp_path)
    path = root / USER_FILE
    write_json(path, b'{\n  "exit_modes": ["reverse"]\n}\n')
    before = path.read_bytes()
    code, out, err = run(
        [
            "config",
            "set",
            STRATEGY_NAME,
            "instruments.win.channel_period.M1",
            json.dumps(BAD_RANGE),
        ],
        root,
    )
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "config_invalid_value"
    assert payload["file"] == USER_FILE
    assert payload["field"] == "instruments.win.channel_period.M1.from"
    assert payload["message"] and payload["hint"]
    assert path.read_bytes() == before


def test_create_command_writes_ranges_and_warns(tmp_path, run):
    root = make_project(tmp_path, beta=True)
    code, out, err = run(
        [
            "config",
            "create",
            STRATEGY_NAME,
            "--instrument",
            "beta",
            "--from",
            "win",
        ],
        root,
    )
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["name"] == STRATEGY_NAME
    assert payload["fields"]["instruments"]["origin"] == "user"
    assert "point" in payload["warning"].lower()
    assert "review" in payload["warning"].lower()
    data = json.loads((root / USER_FILE).read_text(encoding="utf-8"))
    assert set(data) == {"instruments"}
    assert set(data["instruments"]) == {"beta"}
    code, out, err = run(
        [
            "config",
            "create",
            STRATEGY_NAME,
            "--instrument",
            "beta",
            "--from",
            "win",
        ],
        root,
    )
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "config_invalid_value"
    assert payload["field"] == "instruments.beta"


def test_create_command_refuses_asset_without_sheet(tmp_path, run):
    root = make_project(tmp_path)
    code, out, err = run(
        [
            "config",
            "create",
            STRATEGY_NAME,
            "--instrument",
            "gamma",
            "--from",
            "win",
        ],
        root,
    )
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "instrument_not_found"
    assert not (root / USER_FILE).exists()
