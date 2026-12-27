import json
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.models import (
    CONFIG_MODELS,
    ApiConfig,
    DeviceConfig,
    ImportConfig,
    InstrumentSheet,
    SearchConfig,
)
from strategy_lab.config.paths import factory_path, project_root, user_path
from strategy_lab.errors import SlabError

FACTORY = {
    "max_parallel_jobs": 1,
    "max_memory_mb": 1024,
    "data_path": "data",
    "cores": 1,
    "signal_cache_mb": 128,
}
FACTORY_FILE = "configs/defaults/device.json"
USER_FILE = "configs/device.json"


def write_value(path: Path, value: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, bytes):
        path.write_bytes(value)
    else:
        path.write_text(value, encoding="utf-8")


def make_root(
    tmp_path: Path,
    factory: str | bytes | dict | None = None,
    user: str | bytes | dict | None = None,
) -> Path:
    root = tmp_path / "project"
    (root / "configs" / "defaults").mkdir(parents=True, exist_ok=True)
    if factory is None:
        factory = FACTORY
    if isinstance(factory, dict):
        factory = json.dumps(factory)
    if user is not None and isinstance(user, dict):
        user = json.dumps(user)
    write_value(factory_path(root, "device"), factory)
    if user is not None:
        write_value(user_path(root, "device"), user)
    return root


def expect_error(
    root: Path,
    code: str,
    *,
    file: str | None,
    field: str | None = None,
    line: int | None = None,
    name: str = "device",
) -> SlabError:
    with pytest.raises(SlabError) as info:
        load_config(root, name)
    error = info.value
    assert error.code == code
    assert error.file == file
    assert error.field == field
    assert error.line == line
    assert error.message
    assert error.hint
    return error


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_paths_resolve_from_module_not_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root = project_root()
    assert (root / "configs" / "defaults" / "device.json").is_file()
    assert factory_path(root, "device") == root / "configs" / "defaults" / "device.json"
    assert user_path(root, "device") == root / "configs" / "device.json"


def test_public_model_metadata():
    assert CONFIG_MODELS == {
        "api": ApiConfig,
        "device": DeviceConfig,
        "import": ImportConfig,
        "search": SearchConfig,
    }
    schema = DeviceConfig.model_json_schema()
    for field in FACTORY:
        assert schema["properties"][field]["description"]
        assert schema["properties"][field]["examples"]
    assert set(schema["required"]) == set(FACTORY)
    model = DeviceConfig(**FACTORY)
    with pytest.raises(Exception):
        model.max_parallel_jobs = 2
    with pytest.raises(Exception):
        DeviceConfig(**FACTORY, extra_field=1)
    import_schema = ImportConfig.model_json_schema()
    assert import_schema["properties"]["source_path"]["description"]
    assert import_schema["properties"]["source_path"]["examples"]
    assert import_schema["required"] == ["source_path"]
    import_model = ImportConfig(source_path="data/source")
    with pytest.raises(Exception):
        import_model.source_path = "other"
    with pytest.raises(Exception):
        ImportConfig(source_path="data/source", extra_field=1)


def test_real_repository_factory_loads_cleanly(factory_root):
    root = project_root()
    cases = [
        ("api", ApiConfig),
        ("device", DeviceConfig),
        ("import", ImportConfig),
        ("search", SearchConfig),
        ("instruments/win", InstrumentSheet),
    ]
    before = {name: factory_path(root, name).read_bytes() for name, _ in cases}
    for name, model_cls in cases:
        loaded = load_config(factory_root, name)
        assert loaded.name == name
        assert isinstance(loaded.model, model_cls)
        assert set(loaded.fields) == set(model_cls.model_fields)
        for field, entry in loaded.fields.items():
            assert entry.value == getattr(loaded.model, field)
            assert entry.origin in {"user", "factory"}
    for name, _ in cases:
        assert factory_path(root, name).read_bytes() == before[name]


@pytest.mark.parametrize("user", [None, {}])
def test_missing_or_empty_user_uses_factory(tmp_path, user):
    loaded = load_config(make_root(tmp_path, user=user), "device")
    for field, value in FACTORY.items():
        assert loaded.fields[field].value == value
        assert loaded.fields[field].origin == "factory"
    assert loaded.model.max_parallel_jobs == 1
    assert loaded.model.max_memory_mb == 1024
    assert loaded.model.data_path == "data"
    assert loaded.model.cores == 1
    assert loaded.model.signal_cache_mb == 128


def test_user_values_override_with_origin(tmp_path):
    loaded = load_config(make_root(tmp_path, user={"max_parallel_jobs": 4}), "device")
    assert loaded.fields["max_parallel_jobs"].value == 4
    assert loaded.fields["max_parallel_jobs"].origin == "user"
    assert loaded.model.max_parallel_jobs == 4
    assert loaded.fields["max_memory_mb"].origin == "factory"
    assert loaded.fields["data_path"].origin == "factory"


def test_user_value_equal_to_factory_keeps_user_origin(tmp_path):
    loaded = load_config(make_root(tmp_path, user={"data_path": "data"}), "device")
    assert loaded.fields["data_path"].value == "data"
    assert loaded.fields["data_path"].origin == "user"
    assert loaded.fields["max_parallel_jobs"].origin == "factory"


def test_factory_missing_field_refused_even_if_user_provides_it(tmp_path):
    factory = {"max_parallel_jobs": 1, "max_memory_mb": 1024}
    root = make_root(tmp_path, factory=factory, user={"data_path": "other"})
    expect_error(root, "config_invalid_value", file=FACTORY_FILE, field="data_path")


def test_unknown_config_and_missing_factory(tmp_path):
    root = make_root(tmp_path)
    expect_error(root, "config_not_found", file=None, name="storage")
    factory_path(root, "device").unlink()
    expect_error(root, "config_not_found", file=FACTORY_FILE)


def test_malformed_json_reports_line(tmp_path):
    user = '{\n  "max_parallel_jobs": 4,\n  "max_memory_mb":\n}\n'
    root = make_root(tmp_path, user=user)
    expect_error(root, "config_invalid_json", file=USER_FILE, line=4)


@pytest.mark.parametrize(
    ("user", "line"),
    [
        ("[1, 2]", None),
        ('"text"', None),
        ("null", None),
        ("", 1),
        ("  \n ", 1),
        ('{"max_parallel_jobs": NaN}', None),
        ('{"max_memory_mb": Infinity}', None),
        (b'\xff\xfe{"max_parallel_jobs": 4}', None),
    ],
)
def test_invalid_json_forms(tmp_path, user, line):
    root = make_root(tmp_path, user=user)
    expect_error(root, "config_invalid_json", file=USER_FILE, line=line)


def test_utf8_bom_accepted_in_factory_and_user(tmp_path):
    factory = b"\xef\xbb\xbf" + json.dumps(FACTORY).encode("utf-8")
    user = b'\xef\xbb\xbf{"max_parallel_jobs": 4}'
    loaded = load_config(make_root(tmp_path, factory=factory, user=user), "device")
    assert loaded.model.max_parallel_jobs == 4
    assert loaded.fields["max_parallel_jobs"].origin == "user"
    assert loaded.fields["max_memory_mb"].value == 1024
    assert loaded.fields["max_memory_mb"].origin == "factory"


@pytest.mark.parametrize(
    ("factory", "user", "file"),
    [
        (None, {"threads": 4}, USER_FILE),
        ({**FACTORY, "batch_size": 8}, None, FACTORY_FILE),
    ],
)
def test_unknown_field_refused(tmp_path, factory, user, file):
    root = make_root(tmp_path, factory=factory, user=user)
    field = "batch_size" if file == FACTORY_FILE else "threads"
    expect_error(root, "config_unknown_field", file=file, field=field)


def test_duplicate_field_refused(tmp_path):
    user = '{"max_parallel_jobs": 4, "max_parallel_jobs": 2}'
    root = make_root(tmp_path, user=user)
    expect_error(
        root, "config_duplicate_field", file=USER_FILE, field="max_parallel_jobs"
    )


@pytest.mark.parametrize(
    ("user", "field"),
    [
        ({"max_parallel_jobs": "4"}, "max_parallel_jobs"),
        ({"max_parallel_jobs": 4.0}, "max_parallel_jobs"),
        ({"max_parallel_jobs": True}, "max_parallel_jobs"),
        ({"max_parallel_jobs": None}, "max_parallel_jobs"),
        ({"max_parallel_jobs": 0}, "max_parallel_jobs"),
        ({"max_parallel_jobs": -3}, "max_parallel_jobs"),
        ({"max_parallel_jobs": [4]}, "max_parallel_jobs"),
        ({"max_memory_mb": "1024"}, "max_memory_mb"),
        ({"max_memory_mb": 1024.0}, "max_memory_mb"),
        ({"max_memory_mb": False}, "max_memory_mb"),
        ({"max_memory_mb": None}, "max_memory_mb"),
        ({"max_memory_mb": 0}, "max_memory_mb"),
        ({"max_memory_mb": -1}, "max_memory_mb"),
        ({"data_path": 4}, "data_path"),
        ({"data_path": None}, "data_path"),
        ({"data_path": True}, "data_path"),
        ({"data_path": ""}, "data_path"),
        ({"data_path": "   "}, "data_path"),
        ({"data_path": "\t\n"}, "data_path"),
        ({"max_parallel_jobs": 4, "max_memory_mb": 0}, "max_memory_mb"),
    ],
)
def test_invalid_values_refused(tmp_path, user, field):
    root = make_root(tmp_path, user=user)
    expect_error(root, "config_invalid_value", file=USER_FILE, field=field)


@pytest.mark.parametrize(
    "value",
    ["[" * 20000 + "]" * 20000, '{"a":' * 20000 + "1" + "}" * 20000],
)
def test_nesting_beyond_every_c_recursion_limit_is_invalid_json(tmp_path, value):
    root = make_root(tmp_path, user='{"data_path": ' + value + "}")
    expect_error(root, "config_invalid_json", file=USER_FILE)


@pytest.mark.parametrize(
    "value",
    ["[" * 50 + "]" * 50, '{"a":' * 50 + "1" + "}" * 50],
)
def test_accepted_nesting_with_wrong_type_is_invalid_value(tmp_path, value):
    root = make_root(tmp_path, user='{"data_path": ' + value + "}")
    expect_error(root, "config_invalid_value", file=USER_FILE, field="data_path")


def test_huge_integer_is_invalid_json(tmp_path):
    root = make_root(tmp_path, user='{"max_parallel_jobs": ' + "9" * 5000 + "}")
    expect_error(root, "config_invalid_json", file=USER_FILE)


def test_loading_never_modifies_files(tmp_path):
    root = make_root(tmp_path, user={"max_parallel_jobs": 4})
    before = snapshot(root)
    load_config(root, "device")
    assert snapshot(root) == before

    bad = make_root(tmp_path / "bad", user={"max_parallel_jobs": 0})
    before_bad = snapshot(bad)
    with pytest.raises(SlabError):
        load_config(bad, "device")
    assert snapshot(bad) == before_bad
