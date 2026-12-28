import json
from pathlib import Path

from strategy_lab.config.models import ImportConfig, InstrumentSheet

DEVICE = {
    "max_parallel_jobs": 1,
    "max_memory_mb": 1024,
    "data_path": "data",
    "cores": 1,
    "signal_cache_mb": 128,
}
IMPORT = {"source_path": "data/source"}
INSTRUMENT = {
    "source_folder": "ALPHA_N",
    "source_symbol": "ALPHA$N",
    "price_scale": 100,
    "tick_size": 0.5,
    "point_value": 2.5,
    "currency": "USD",
    "timezone": "UTC",
    "clock_offset_minutes": 360,
    "brokerage": 0.0,
    "fees": 0.25,
    "slippage_ticks": 1,
    "holdout_months": 6,
}
ALPHA = "instruments/alpha"
BETA = "instruments/beta"
USER_ALPHA = "configs/instruments/alpha.json"
USER_BETA = "configs/instruments/beta.json"


def write_value(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, bytes):
        path.write_bytes(value)
    elif isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")
    return path


def make_root(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    defaults = root / "configs" / "defaults"
    write_value(defaults / "device.json", DEVICE)
    write_value(defaults / "import.json", IMPORT)
    return root


def snapshot(path: Path) -> dict[str, bytes]:
    return {
        item.relative_to(path).as_posix(): item.read_bytes()
        for item in sorted(path.rglob("*"))
        if item.is_file()
    }


def error_payload(err: str) -> dict:
    payload = json.loads(err)
    assert payload["code"] and payload["message"] and payload["hint"]
    return payload


def test_list_includes_import_and_instruments_sorted(tmp_path, run):
    root = make_root(tmp_path)
    factory_dir = root / "configs" / "defaults" / "instruments"
    user_dir = root / "configs" / "instruments"
    write_value(factory_dir / "alpha.json", INSTRUMENT)
    write_value(factory_dir / "gamma.json", INSTRUMENT)
    write_value(factory_dir / "UPPER.json", b"{}")
    write_value(factory_dir / "bad-name.json", b"{}")
    write_value(user_dir / "beta.json", b"{")
    write_value(user_dir / "gamma.json", {"holdout_months": 8})
    write_value(user_dir / "note.txt", b"{}")
    before = snapshot(root / "configs" / "defaults")
    code, out, err = run(["config", "list"], root)
    assert code == 0 and err == ""
    assert snapshot(root / "configs" / "defaults") == before
    assert json.loads(out) == {
        "configs": [
            {
                "name": "api",
                "factory_file": "configs/defaults/api.json",
                "user_file": "configs/api.json",
                "user_file_exists": False,
            },
            {
                "name": "device",
                "factory_file": "configs/defaults/device.json",
                "user_file": "configs/device.json",
                "user_file_exists": False,
            },
            {
                "name": "import",
                "factory_file": "configs/defaults/import.json",
                "user_file": "configs/import.json",
                "user_file_exists": False,
            },
            {
                "name": ALPHA,
                "factory_file": "configs/defaults/instruments/alpha.json",
                "user_file": USER_ALPHA,
                "user_file_exists": False,
            },
            {
                "name": BETA,
                "factory_file": None,
                "user_file": USER_BETA,
                "user_file_exists": True,
            },
            {
                "name": "instruments/gamma",
                "factory_file": "configs/defaults/instruments/gamma.json",
                "user_file": "configs/instruments/gamma.json",
                "user_file_exists": True,
            },
            {
                "name": "search",
                "factory_file": "configs/defaults/search.json",
                "user_file": "configs/search.json",
                "user_file_exists": False,
            },
        ]
    }


def test_cli_import_commands(tmp_path, run):
    root = make_root(tmp_path)
    code, out, err = run(["config", "show", "import"], root)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["name"] == "import"
    entry = payload["fields"]["source_path"]
    info = ImportConfig.model_fields["source_path"]
    assert entry == {
        "value": "data/source",
        "origin": "factory",
        "description": info.description,
        "example": info.examples[0],
    }
    code, out, err = run(["config", "schema", "import"], root)
    assert code == 0 and err == ""
    assert json.loads(out) == ImportConfig.model_json_schema()
    path = root / "configs" / "import.json"
    code, out, err = run(
        ["config", "set", "import", "source_path", "missing/folder"], root
    )
    assert code == 0 and err == ""
    assert json.loads(out)["fields"]["source_path"]["value"] == "missing/folder"
    assert path.read_text(encoding="utf-8") == (
        '{\n  "source_path": "missing/folder"\n}\n'
    )
    assert not (root / "missing").exists()
    code, out, err = run(["config", "reset", "import", "source_path"], root)
    assert code == 0 and err == ""
    assert not path.exists()
    assert json.loads(out)["fields"]["source_path"] == {
        "value": "data/source",
        "origin": "factory",
        "description": info.description,
        "example": info.examples[0],
    }
    run(["config", "set", "import", "source_path", "other"], root)
    code, out, err = run(["config", "reset", "import"], root)
    assert code == 0 and err == ""
    assert not path.exists()
    assert json.loads(out)["fields"]["source_path"]["value"] == "data/source"


def test_cli_instrument_commands(tmp_path, run):
    root = make_root(tmp_path)
    write_value(
        root / "configs" / "defaults" / "instruments" / "alpha.json", INSTRUMENT
    )
    code, out, err = run(["config", "show", ALPHA], root)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["name"] == ALPHA
    assert set(payload["fields"]) == set(InstrumentSheet.model_fields)
    assert all(entry["origin"] == "factory" for entry in payload["fields"].values())
    assert payload["fields"]["holdout_months"] == {
        "value": 6,
        "origin": "factory",
        "description": InstrumentSheet.model_fields["holdout_months"].description,
        "example": InstrumentSheet.model_fields["holdout_months"].examples[0],
    }
    code, out, err = run(["config", "schema", ALPHA], root)
    assert code == 0 and err == ""
    assert json.loads(out) == InstrumentSheet.model_json_schema(by_alias=True)
    assert not (root / "configs" / "instruments").exists()
    code, out, err = run(["config", "set", ALPHA, "holdout_months", "0"], root)
    assert code == 1 and out == ""
    payload = error_payload(err)
    assert payload["code"] == "config_invalid_value"
    assert payload["file"] == USER_ALPHA
    assert payload["field"] == "holdout_months"
    assert not (root / USER_ALPHA).exists()
    code, out, err = run(["config", "set", ALPHA, "holdout_months", "8"], root)
    assert code == 0 and err == ""
    path = root / USER_ALPHA
    assert path.read_text(encoding="utf-8") == '{\n  "holdout_months": 8\n}\n'
    payload = json.loads(out)
    assert payload["fields"]["holdout_months"]["value"] == 8
    assert payload["fields"]["holdout_months"]["origin"] == "user"
    assert payload["fields"]["price_scale"]["origin"] == "factory"
    code, out, err = run(["config", "reset", ALPHA, "holdout_months"], root)
    assert code == 0 and err == ""
    assert not path.exists()
    assert json.loads(out)["fields"]["holdout_months"]["origin"] == "factory"


def test_cli_user_only_instrument_and_missing_errors(tmp_path, run):
    root = make_root(tmp_path)
    beta = write_value(root / USER_BETA, INSTRUMENT)
    code, out, err = run(["config", "show", BETA], root)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["name"] == BETA
    assert all(entry["origin"] == "user" for entry in payload["fields"].values())
    code, out, err = run(["config", "schema", BETA], root)
    assert code == 0 and err == ""
    assert json.loads(out) == InstrumentSheet.model_json_schema(by_alias=True)
    code, out, err = run(["config", "set", BETA, "holdout_months", "8"], root)
    assert code == 0 and err == ""
    data = json.loads(beta.read_text(encoding="utf-8"))
    assert set(data) == set(INSTRUMENT)
    assert data["holdout_months"] == 8
    before = beta.read_bytes()
    code, out, err = run(["config", "reset", BETA, "holdout_months"], root)
    assert code == 1 and out == ""
    payload = error_payload(err)
    assert payload["code"] == "config_invalid_value"
    assert payload["file"] == USER_BETA
    assert payload["field"] == "holdout_months"
    assert "no factory value" in payload["hint"].lower()
    assert "set" in payload["hint"].lower()
    assert beta.read_bytes() == before
    code, out, err = run(["config", "reset", BETA], root)
    assert code == 0 and err == ""
    assert json.loads(out) == {"name": BETA, "fields": {}}
    assert not beta.exists()
    for argv in (["config", "show", BETA], ["config", "schema", BETA]):
        code, out, err = run(argv, root)
        assert code == 1 and out == ""
        assert error_payload(err)["code"] == "instrument_not_found"


def test_cli_invalid_instrument_names_are_config_not_found(tmp_path, run):
    root = make_root(tmp_path)
    write_value(
        root / "configs" / "defaults" / "instruments" / "alpha.json", INSTRUMENT
    )
    write_value(root / USER_ALPHA, {"holdout_months": 8})
    before = snapshot(root)
    for name in (
        "instruments/",
        "instruments/Alpha",
        "instruments/../alpha",
        "instruments/alpha\n",
    ):
        commands = [
            ["config", "show", name],
            ["config", "set", name, "holdout_months", "9"],
            ["config", "reset", name],
            ["config", "reset", name, "holdout_months"],
            ["config", "schema", name],
        ]
        for argv in commands:
            code, out, err = run(argv, root)
            assert code == 1 and out == ""
            payload = error_payload(err)
            assert payload["code"] == "config_not_found"
            assert "file" not in payload
    assert snapshot(root) == before
