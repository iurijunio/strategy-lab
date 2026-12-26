import json
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import factory_path, project_root, user_path
from strategy_lab.config.create import create_strategy_config
from strategy_lab.errors import SlabError

STRATEGY_NAME = "strategies/channel_breakout"
FACTORY_FILE = "configs/defaults/strategies/channel_breakout.json"
USER_FILE = "configs/strategies/channel_breakout.json"
STRATEGY_FACTORY = factory_path(project_root(), STRATEGY_NAME).read_text(
    encoding="utf-8"
)
WIN_SHEET = factory_path(project_root(), "instruments/win").read_text(encoding="utf-8")


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


def make_root(tmp_path, sheets=("win", "beta", "delta"), user=None) -> Path:
    root = tmp_path / "project"
    write_json(factory_path(root, STRATEGY_NAME), STRATEGY_FACTORY)
    for name in sheets:
        write_json(factory_path(root, f"instruments/{name}"), WIN_SHEET)
    if user is not None:
        write_json(user_path(root, STRATEGY_NAME), user)
    return root


def test_create_copies_origin_ranges_to_user_file(tmp_path):
    root = make_root(tmp_path)
    factory_before = factory_path(root, STRATEGY_NAME).read_bytes()
    loaded = create_strategy_config(root, STRATEGY_NAME, "beta", "win")
    data = json.loads(user_path(root, STRATEGY_NAME).read_text(encoding="utf-8"))
    assert set(data) == {"instruments"}
    assert set(data["instruments"]) == {"beta"}
    assert set(data["instruments"]["beta"]) == {
        "channel_period",
        "offset_ticks",
        "min_width_points",
    }
    assert data["instruments"]["beta"]["channel_period"]["M1"]["to"] == 2000
    assert data["instruments"]["beta"]["min_width_points"]["M60"]["to"] == 12800
    assert data["instruments"]["beta"]["min_width_points"]["M1"]["test_zero"] is True
    model = loaded.model
    assert model.instruments["beta"]["channel_period"]["default"].from_ == 5
    assert model.instruments["win"]["channel_period"]["default"].to == 400
    assert loaded.fields["instruments"].origin == "user"
    assert factory_path(root, STRATEGY_NAME).read_bytes() == factory_before


def test_create_keeps_existing_user_overrides_and_copies_merged_origin(tmp_path):
    override = {"from": 10, "to": 500, "step": "10%", "test_zero": False}
    root = make_root(
        tmp_path,
        user={
            "exit_modes": ["reverse"],
            "instruments": {"win": {"channel_period": {"M1": override}}},
        },
    )
    create_strategy_config(root, STRATEGY_NAME, "beta", "win")
    data = json.loads(user_path(root, STRATEGY_NAME).read_text(encoding="utf-8"))
    assert data["exit_modes"] == ["reverse"]
    assert data["instruments"]["win"]["channel_period"]["M1"] == override
    assert data["instruments"]["beta"]["channel_period"]["M1"] == override
    assert data["instruments"]["beta"]["channel_period"]["default"]["to"] == 400


def test_create_refuses_asset_without_sheet(tmp_path):
    root = make_root(tmp_path)
    with pytest.raises(SlabError) as info:
        create_strategy_config(root, STRATEGY_NAME, "gamma", "win")
    error = info.value
    assert error.code == "instrument_not_found"
    assert "gamma" in error.message
    assert not user_path(root, STRATEGY_NAME).exists()
    assert not (root / "configs" / "instruments").exists()
    assert not (root / "configs" / "instruments" / ".device.lock").exists()


def test_create_refuses_origin_without_ranges(tmp_path):
    root = make_root(tmp_path)
    with pytest.raises(SlabError) as info:
        create_strategy_config(root, STRATEGY_NAME, "beta", "delta")
    error = info.value
    assert error.code == "config_invalid_value"
    assert error.field == "instruments.delta"
    assert error.message and error.hint
    assert not user_path(root, STRATEGY_NAME).exists()


def test_create_refuses_destination_with_ranges(tmp_path):
    root = make_root(tmp_path)
    create_strategy_config(root, STRATEGY_NAME, "beta", "win")
    before = user_path(root, STRATEGY_NAME).read_bytes()
    with pytest.raises(SlabError) as info:
        create_strategy_config(root, STRATEGY_NAME, "beta", "win")
    error = info.value
    assert error.code == "config_invalid_value"
    assert error.field == "instruments.beta"
    assert user_path(root, STRATEGY_NAME).read_bytes() == before
    with pytest.raises(SlabError) as info:
        create_strategy_config(root, STRATEGY_NAME, "win", "beta")
    assert info.value.code == "config_invalid_value"
    assert info.value.field == "instruments.win"


def test_create_refuses_unknown_strategy_and_wrong_config_kind(tmp_path):
    root = make_root(tmp_path)
    with pytest.raises(SlabError) as info:
        create_strategy_config(root, "strategies/missing", "beta", "win")
    assert info.value.code == "strategy_not_found"
    with pytest.raises(SlabError) as info:
        create_strategy_config(root, "device", "beta", "win")
    assert info.value.code == "config_invalid_value"
    assert not (root / "configs" / "instruments").exists()
