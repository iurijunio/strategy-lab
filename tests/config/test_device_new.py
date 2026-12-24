import json
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import factory_path, project_root, user_path
from strategy_lab.errors import SlabError

FACTORY = {
    "max_parallel_jobs": 1,
    "max_memory_mb": 1024,
    "data_path": "data",
    "cores": 1,
    "signal_cache_mb": 128,
}
USER_FILE = "configs/device.json"


def make_root(tmp_path, user=None) -> Path:
    root = tmp_path / "project"
    path = factory_path(root, "device")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(FACTORY), encoding="utf-8")
    if user is not None:
        user_path(root, "device").write_text(json.dumps(user), encoding="utf-8")
    return root


def test_device_new_factory_values(factory_root):
    loaded = load_config(factory_root, "device")
    assert loaded.model.cores == 1
    assert loaded.model.signal_cache_mb == 128
    assert loaded.fields["cores"].origin == "factory"


def test_device_memory_descriptions_state_binary_megabyte():
    from strategy_lab.config.models import DeviceConfig

    for field in ("max_memory_mb", "signal_cache_mb"):
        description = DeviceConfig.model_fields[field].description
        assert "1024 * 1024" in description


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("cores", 0),
        ("cores", -1),
        ("cores", 1.0),
        ("cores", True),
        ("cores", "1"),
        ("signal_cache_mb", -1),
        ("signal_cache_mb", 1.0),
        ("signal_cache_mb", True),
        ("signal_cache_mb", "128"),
    ],
)
def test_device_new_values_refused(tmp_path, field, value):
    root = make_root(tmp_path, user={field: value})
    with pytest.raises(SlabError) as info:
        load_config(root, "device")
    error = info.value
    assert (error.code, error.file, error.field) == (
        "config_invalid_value",
        USER_FILE,
        field,
    )
    assert error.message and error.hint


def test_device_new_values_accept_bounds_and_zero(tmp_path):
    loaded = load_config(
        make_root(tmp_path, user={"cores": 4, "signal_cache_mb": 0}), "device"
    )
    assert loaded.model.cores == 4
    assert loaded.model.signal_cache_mb == 0
