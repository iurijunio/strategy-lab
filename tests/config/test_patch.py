import json

import pytest

from strategy_lab.config import commands
from strategy_lab.config.paths import user_path
from strategy_lab.errors import SlabError

USER_FILE = "configs/device.json"


def expect_error(
    func, *args, code: str, file: str | None = None, field: str | None = None
) -> SlabError:
    with pytest.raises(SlabError) as info:
        func(*args)
    error = info.value
    assert (error.code, error.file, error.field) == (code, file, field)
    assert error.message and error.hint
    return error


def test_patch_changes_several_fields_in_one_write(factory_root):
    payload = commands.patch_config(
        factory_root, "device", {"max_parallel_jobs": 4, "data_path": "storage"}
    )
    path = user_path(factory_root, "device")
    assert path.read_text(encoding="utf-8") == (
        '{\n  "max_parallel_jobs": 4,\n  "data_path": "storage"\n}\n'
    )
    assert payload["name"] == "device"
    assert payload["fields"]["max_parallel_jobs"]["value"] == 4
    assert payload["fields"]["max_parallel_jobs"]["origin"] == "user"
    assert payload["fields"]["data_path"]["value"] == "storage"
    assert payload["fields"]["data_path"]["origin"] == "user"
    assert payload["fields"]["max_memory_mb"]["origin"] == "factory"


def test_patch_replaces_whole_nested_field(factory_root):
    base = json.loads(
        (factory_root / "configs" / "defaults" / "instruments" / "win.json").read_text(
            encoding="utf-8"
        )
    )
    commands.patch_config(
        factory_root,
        "instruments/win",
        {"timeframes": ["M1", "M5"], "slippage_ticks": 2},
    )
    path = user_path(factory_root, "instruments/win")
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "timeframes": ["M1", "M5"],
        "slippage_ticks": 2,
    }
    payload = commands.show_config(factory_root, "instruments/win")
    assert payload["fields"]["timeframes"]["value"] == ["M1", "M5"]
    assert payload["fields"]["timeframes"]["origin"] == "user"
    assert payload["fields"]["holdout_months"]["value"] == base["holdout_months"]
    assert payload["fields"]["holdout_months"]["origin"] == "factory"


def test_show_strategy_returns_ranges_as_plain_json(factory_root):
    payload = commands.show_config(factory_root, "strategies/channel_breakout")
    json.dumps(payload)
    instruments = payload["fields"]["instruments"]
    assert instruments["origin"] == "factory"
    assert isinstance(instruments["value"], dict)
    assert instruments["value"]["win"]["channel_period"]["M1"] == {
        "from": 5,
        "to": 2000,
        "step": "10%",
        "test_zero": False,
    }


def test_set_rejects_dotted_field_with_empty_part(factory_root):
    expect_error(
        commands.set_config,
        factory_root,
        "instruments/win",
        "stop_points..M60",
        '{"from": 100, "to": 200, "step": 25}',
        code="config_unknown_field",
        file="configs/instruments/win.json",
        field="stop_points..M60",
    )
    assert not user_path(factory_root, "instruments/win").exists()


def test_patch_one_bad_field_leaves_file_byte_identical(factory_root):
    path = user_path(factory_root, "device")
    path.parent.mkdir(parents=True, exist_ok=True)
    initial = b'{\n  "max_parallel_jobs": 4\n}\n'
    path.write_bytes(initial)
    expect_error(
        commands.patch_config,
        factory_root,
        "device",
        {"max_parallel_jobs": 8, "max_memory_mb": 0},
        code="config_invalid_value",
        file=USER_FILE,
        field="max_memory_mb",
    )
    assert path.read_bytes() == initial
    assert not list((factory_root / "configs").rglob("*.tmp"))


def test_patch_unknown_field_is_refused_without_writing(factory_root):
    expect_error(
        commands.patch_config,
        factory_root,
        "device",
        {"max_parallel_jobs": 4, "threads": 8},
        code="config_unknown_field",
        file=USER_FILE,
        field="threads",
    )
    assert not user_path(factory_root, "device").exists()


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"threads": 8}, "threads"),
        ({"threads": 8, "bogus": 1}, "threads"),
        ({"max_memory_mb": 0, "threads": 8}, "threads"),
        ({"threads": 8, "max_memory_mb": 0}, "threads"),
    ],
)
def test_patch_unknown_field_error_shape(factory_root, changes, field):
    error = expect_error(
        commands.patch_config,
        factory_root,
        "device",
        changes,
        code="config_unknown_field",
        file=USER_FILE,
        field=field,
    )
    assert error.message == f"Unknown field '{field}' in '{USER_FILE}'."
    assert error.hint == (
        "Allowed fields: max_parallel_jobs, max_memory_mb, data_path, "
        "cores, signal_cache_mb."
    )
    assert not user_path(factory_root, "device").exists()


def test_reset_several_fields_keeps_other_user_fields(factory_root):
    commands.patch_config(
        factory_root, "device", {"max_parallel_jobs": 4, "data_path": "storage"}
    )
    payload = commands.reset_config(factory_root, "device", ["max_parallel_jobs"])
    path = user_path(factory_root, "device")
    assert path.read_text(encoding="utf-8") == '{\n  "data_path": "storage"\n}\n'
    assert payload["fields"]["max_parallel_jobs"]["origin"] == "factory"
    assert payload["fields"]["max_parallel_jobs"]["value"] == 1
    assert payload["fields"]["data_path"]["origin"] == "user"


def test_reset_several_fields_in_one_call(factory_root):
    commands.patch_config(
        factory_root,
        "device",
        {"max_parallel_jobs": 4, "data_path": "storage", "cores": 2},
    )
    commands.reset_config(factory_root, "device", ["max_parallel_jobs", "cores"])
    path = user_path(factory_root, "device")
    assert path.read_text(encoding="utf-8") == '{\n  "data_path": "storage"\n}\n'


def test_reset_unknown_field_is_refused_without_writing(factory_root):
    commands.patch_config(factory_root, "device", {"max_parallel_jobs": 4})
    path = user_path(factory_root, "device")
    before = path.read_bytes()
    expect_error(
        commands.reset_config,
        factory_root,
        "device",
        ["max_parallel_jobs", "threads"],
        code="config_unknown_field",
        file=USER_FILE,
        field="threads",
    )
    assert path.read_bytes() == before


def test_whole_file_reset_removes_user_file(factory_root):
    commands.patch_config(factory_root, "device", {"max_parallel_jobs": 4})
    path = user_path(factory_root, "device")
    assert path.exists()
    payload = commands.reset_config(factory_root, "device")
    assert not path.exists()
    assert payload["name"] == "device"
    assert all(entry["origin"] == "factory" for entry in payload["fields"].values())


def test_reset_fields_on_instrument_without_factory_keeps_behaviour(factory_root):
    name = "instruments/alpha"
    data = json.loads(
        (factory_root / "configs" / "defaults" / "instruments" / "win.json").read_text(
            encoding="utf-8"
        )
    )
    path = user_path(factory_root, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    error = expect_error(
        commands.reset_config,
        factory_root,
        name,
        ["holdout_months"],
        code="config_invalid_value",
        file=f"configs/{name}.json",
        field="holdout_months",
    )
    assert "no factory value" in error.hint.lower()
    assert "set" in error.hint.lower()
    assert path.read_bytes() == before
    payload = commands.reset_config(factory_root, name)
    assert not path.exists()
    assert payload == {"name": name, "fields": {}}
