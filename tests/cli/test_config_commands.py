import json
from types import SimpleNamespace

import pytest

import strategy_lab.strategies as strategy_registry
from strategy_lab.config.models import DeviceConfig
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy

USER_FILE = "configs/device.json"
FACTORY_FILE = "configs/defaults/device.json"
BASE_USER = b'{\n  "max_parallel_jobs": 4\n}\n'


def test_list_reports_files_and_survives_malformed_configs(
    project, run, write_user, write_factory, defaults_snapshot
):
    code, out, err = run(["config", "list"], project)
    assert code == 0 and err == ""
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
                "factory_file": FACTORY_FILE,
                "user_file": USER_FILE,
                "user_file_exists": False,
            },
            {
                "name": "import",
                "factory_file": "configs/defaults/import.json",
                "user_file": "configs/import.json",
                "user_file_exists": False,
            },
            {
                "name": "search",
                "factory_file": "configs/defaults/search.json",
                "user_file": "configs/search.json",
                "user_file_exists": False,
            },
        ]
    }
    write_user(project, b"{")
    code, out, err = run(["config", "list"], project)
    assert code == 0 and err == ""
    device = next(
        item for item in json.loads(out)["configs"] if item["name"] == "device"
    )
    assert device["user_file_exists"] is True
    factory = project / FACTORY_FILE
    original = factory.read_bytes()
    write_factory(project, b"{")
    before = defaults_snapshot()
    code, out, err = run(["config", "list"], project)
    assert code == 0 and err == ""
    assert defaults_snapshot() == before
    write_factory(project, original)


def test_list_output_stays_byte_identical(project, run):
    code, out, err = run(["config", "list"], project)
    assert (code, err) == (0, "")
    assert out == (
        '{"configs": ['
        '{"name": "api", "factory_file": "configs/defaults/api.json", '
        '"user_file": "configs/api.json", "user_file_exists": false}, '
        '{"name": "device", "factory_file": "configs/defaults/device.json", '
        '"user_file": "configs/device.json", "user_file_exists": false}, '
        '{"name": "import", "factory_file": "configs/defaults/import.json", '
        '"user_file": "configs/import.json", "user_file_exists": false}, '
        '{"name": "search", "factory_file": "configs/defaults/search.json", '
        '"user_file": "configs/search.json", "user_file_exists": false}]}\n'
    )


def test_show_lists_each_field_with_details(project, run):
    code, out, err = run(["config", "show", "device"], project)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["name"] == "device"
    fields = payload["fields"]
    assert set(fields) == set(DeviceConfig.model_fields)
    for field, entry in fields.items():
        info = DeviceConfig.model_fields[field]
        assert set(entry) == {"value", "origin", "description", "example"}
        assert entry["origin"] == "factory"
        assert entry["description"] == info.description
        assert entry["example"] == info.examples[0]
    assert fields["max_parallel_jobs"]["value"] == 1
    assert fields["max_memory_mb"]["value"] == 1024
    assert fields["data_path"]["value"] == "data"
    assert fields["cores"]["value"] == 1
    assert fields["signal_cache_mb"]["value"] == 128


def test_set_updates_value_and_keeps_show_shape(project, run):
    code, out, err = run(["config", "set", "device", "max_parallel_jobs", "4"], project)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["fields"]["max_parallel_jobs"]["value"] == 4
    assert payload["fields"]["max_parallel_jobs"]["origin"] == "user"
    assert payload["fields"]["max_memory_mb"]["origin"] == "factory"
    path = project / USER_FILE
    assert path.read_text(encoding="utf-8") == '{\n  "max_parallel_jobs": 4\n}\n'
    code, shown, err = run(["config", "show", "device"], project)
    assert code == 0 and err == ""
    assert json.loads(shown) == payload
    code, out, err = run(["config", "set", "device", "data_path", "123"], project)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["fields"]["data_path"]["value"] == "123"
    assert payload["fields"]["data_path"]["origin"] == "user"
    assert payload["fields"]["max_parallel_jobs"]["value"] == 4
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "max_parallel_jobs": 4,
        "data_path": "123",
    }


def test_output_is_ascii_but_text_field_stays_exact(project, run):
    code, out, err = run(
        ["config", "set", "device", "data_path", "dados-ação"], project
    )
    assert code == 0 and err == ""
    assert out.isascii()
    payload = json.loads(out)
    assert payload["fields"]["data_path"]["value"] == "dados-ação"
    path = project / USER_FILE
    assert json.loads(path.read_text(encoding="utf-8"))["data_path"] == "dados-ação"
    code, out, err = run(["config", "show", "device"], project)
    assert code == 0 and err == ""
    assert out.isascii()
    assert json.loads(out)["fields"]["data_path"]["value"] == "dados-ação"


@pytest.mark.parametrize(
    ("field", "raw"),
    [
        ("max_parallel_jobs", '"4"'),
        ("max_parallel_jobs", "4.0"),
        ("max_parallel_jobs", "true"),
        ("max_parallel_jobs", "abc"),
        ("max_parallel_jobs", "NaN"),
        ("max_parallel_jobs", "9" * 5000),
        ("max_parallel_jobs", "-1"),
        ("data_path", "   "),
    ],
)
def test_refused_set_leaves_file_byte_equal(project, run, write_user, field, raw):
    path = write_user(project, BASE_USER)
    code, out, err = run(["config", "set", "device", field, raw], project)
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "config_invalid_value"
    assert payload["file"] == USER_FILE
    assert payload["field"] == field
    assert payload["message"] and payload["hint"]
    assert path.read_bytes() == BASE_USER
    files = {p.name for p in (project / "configs").iterdir() if p.is_file()}
    assert files == {"device.json"}


@pytest.mark.parametrize(
    "argv",
    [
        ["config", "show", "storage"],
        ["config", "set", "storage", "max_parallel_jobs", "4"],
        ["config", "reset", "storage"],
        ["config", "reset", "storage", "max_parallel_jobs"],
        ["config", "schema", "storage"],
    ],
)
def test_unknown_config_keeps_config_not_found(project, run, argv):
    code, out, err = run(argv, project)
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "config_not_found"
    assert payload["message"] and payload["hint"]
    assert "file" not in payload


def test_unknown_field_keeps_config_unknown_field(project, run, write_user):
    code, out, err = run(["config", "set", "device", "threads", "4"], project)
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "config_unknown_field"
    assert payload["field"] == "threads"
    assert payload["file"] == USER_FILE
    assert payload["hint"] == (
        "Allowed fields: max_parallel_jobs, max_memory_mb, data_path, "
        "cores, signal_cache_mb."
    )
    assert not (project / USER_FILE).exists()
    code, out, err = run(["config", "reset", "device", "threads"], project)
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "config_unknown_field"
    assert payload["field"] == "threads"
    write_user(project, '{"threads": 4}\n')
    code, out, err = run(["config", "show", "device"], project)
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "config_unknown_field"
    assert payload["field"] == "threads"


def install_reserved_strategy(monkeypatch):
    strategy = Strategy(
        name="reserved_probe",
        label="Reserved probe",
        params=(
            ParamSpec(
                name="target",
                label="Target",
                kind="signal",
                type="int",
                min=1,
                max=None,
                default=1,
                step=1,
                step_mode="fixed",
            ),
        ),
        warmup=lambda values: 0,
        signal=lambda *args: None,
    )

    class Info:
        name = "reserved_probe"

    monkeypatch.setattr(
        strategy_registry.pkgutil,
        "iter_modules",
        lambda path: [Info()],
    )
    monkeypatch.setattr(
        strategy_registry.importlib,
        "import_module",
        lambda name: SimpleNamespace(
            declaration=strategy, build_strategy=lambda: strategy
        ),
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["config", "show", "strategies/reserved_probe"],
        ["config", "schema", "strategies/reserved_probe"],
        ["config", "reset", "strategies/reserved_probe"],
        ["config", "set", "strategies/reserved_probe", "exit_modes", '["reverse"]'],
    ],
)
def test_config_commands_answer_json_for_reserved_strategy(
    project, run, monkeypatch, argv
):
    install_reserved_strategy(monkeypatch)
    code, out, err = run(argv, project)
    assert code == 1
    assert out == ""
    assert "Traceback" not in err
    payload = json.loads(err)
    assert payload["code"] == "strategy_invalid"
    assert "reserved_probe" in payload["message"]
    assert "target" in payload["message"]
    assert payload["hint"]


def test_reset_field_then_whole_config(project, run):
    run(["config", "set", "device", "max_parallel_jobs", "4"], project)
    run(["config", "set", "device", "data_path", "storage"], project)
    code, out, err = run(["config", "reset", "device", "max_parallel_jobs"], project)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["fields"]["max_parallel_jobs"]["value"] == 1
    assert payload["fields"]["max_parallel_jobs"]["origin"] == "factory"
    assert payload["fields"]["data_path"]["origin"] == "user"
    path = project / USER_FILE
    assert path.read_text(encoding="utf-8") == '{\n  "data_path": "storage"\n}\n'
    code, out, err = run(["config", "reset", "device", "data_path"], project)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert not path.exists()
    assert all(entry["origin"] == "factory" for entry in payload["fields"].values())
    code, out, err = run(["config", "reset", "device"], project)
    assert code == 0 and err == "" and out
    assert not path.exists()


def test_reset_malformed_file(project, run, write_user):
    malformed = b'{"max_parallel_jobs": 0,'
    path = write_user(project, malformed)
    code, out, err = run(["config", "reset", "device", "max_parallel_jobs"], project)
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "config_invalid_json"
    assert payload["file"] == USER_FILE
    assert path.read_bytes() == malformed
    code, out, err = run(["config", "reset", "device"], project)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert not path.exists()
    assert all(entry["origin"] == "factory" for entry in payload["fields"].values())


def test_schema_returns_model_schema(project, run):
    code, out, err = run(["config", "schema", "device"], project)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload == DeviceConfig.model_json_schema()
    assert payload["properties"]["max_parallel_jobs"]["description"]
