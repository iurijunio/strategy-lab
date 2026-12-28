import json
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import factory_path, project_root, user_path
from strategy_lab.config.store import reset_value, set_value
from strategy_lab.errors import SlabError

WIN_NAME = "instruments/win"
WIN_FACTORY = factory_path(project_root(), WIN_NAME).read_text(encoding="utf-8")
STRATEGY_NAME = "strategies/channel_breakout"
STRATEGY_FACTORY = factory_path(project_root(), STRATEGY_NAME).read_text(
    encoding="utf-8"
)
STRATEGY_USER_FILE = "configs/strategies/channel_breakout.json"
RANGE = {"from": 10, "to": 500, "step": "10%", "test_zero": False}


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, bytes):
        path.write_bytes(value)
    elif isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


def make_strategy_root(tmp_path, user=None, raw_user=None) -> Path:
    root = tmp_path / "project"
    write_json(factory_path(root, STRATEGY_NAME), STRATEGY_FACTORY)
    if raw_user is not None:
        path = user_path(root, STRATEGY_NAME)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw_user)
    elif user is not None:
        write_json(user_path(root, STRATEGY_NAME), user)
    return root


def make_win_root(tmp_path, user=None) -> Path:
    root = tmp_path / "project"
    write_json(factory_path(root, WIN_NAME), WIN_FACTORY)
    if user is not None:
        write_json(user_path(root, WIN_NAME), user)
    return root


def test_stop_points_user_timeframe_merges_with_factory_default(tmp_path):
    user = {
        "stop_points": {
            "M60": {"from": 100, "to": 200, "step": 25},
        }
    }
    root = make_win_root(tmp_path, user)
    loaded = load_config(root, WIN_NAME)
    assert loaded.model.stop_points["default"].to == 1400
    assert loaded.model.stop_points["M60"].step == 25
    assert loaded.fields["stop_points"].origin == "user"
    assert loaded.fields["timeframes"].origin == "factory"


def test_stop_points_user_range_replaced_whole(tmp_path):
    user = {"stop_points": {"default": {"from": 200, "to": 400}}}
    root = make_win_root(tmp_path, user)
    with pytest.raises(SlabError) as info:
        load_config(root, WIN_NAME)
    error = info.value
    assert (error.code, error.file, error.field) == (
        "config_invalid_value",
        "configs/instruments/win.json",
        "stop_points.default.step",
    )


def test_instrument_lists_replaced_whole(tmp_path):
    root = make_win_root(tmp_path, {"timeframes": ["M1"], "trading_days": ["mon"]})
    loaded = load_config(root, WIN_NAME)
    assert loaded.model.timeframes == ["M1"]
    assert loaded.model.trading_days == ["mon"]


def test_set_instrument_dotted_timeframe_range(tmp_path):
    root = make_win_root(tmp_path)
    full = {"from": 100, "to": 200, "step": 25}
    loaded = set_value(root, WIN_NAME, "stop_points.M60", full)
    data = json.loads(user_path(root, WIN_NAME).read_text(encoding="utf-8"))
    assert data == {"stop_points": {"M60": full}}
    assert loaded.model.stop_points["M60"].to == 200
    assert loaded.model.stop_points["default"].to == 1400
    loaded = reset_value(root, WIN_NAME, "stop_points.M60")
    assert not user_path(root, WIN_NAME).exists()
    assert "M60" not in loaded.model.stop_points


def test_refused_nested_set_leaves_bytes_identical(tmp_path):
    raw = b'{\n  "exit_modes": ["reverse"]\n}\n'
    root = make_strategy_root(tmp_path, raw_user=raw)
    path = user_path(root, STRATEGY_NAME)
    bad = {"from": 500, "to": 100, "step": "10%", "test_zero": False}
    with pytest.raises(SlabError) as info:
        set_value(root, STRATEGY_NAME, "instruments.win.channel_period.M1", bad)
    error = info.value
    assert (error.code, error.file, error.field) == (
        "config_invalid_value",
        STRATEGY_USER_FILE,
        "instruments.win.channel_period.M1.from",
    )
    assert path.read_bytes() == raw
    files = {item.name for item in (root / "configs" / "strategies").iterdir()}
    assert files == {"channel_breakout.json"}


def test_reset_nested_absent_field_does_not_write(tmp_path, monkeypatch):
    root = make_strategy_root(tmp_path, user={"exit_modes": ["reverse"]})
    path = user_path(root, STRATEGY_NAME)
    before = path.read_bytes()

    def forbid_replace(src, dst):
        raise AssertionError("write attempted")

    monkeypatch.setattr("strategy_lab.config.files.os.replace", forbid_replace)
    loaded = reset_value(root, STRATEGY_NAME, "instruments.win.channel_period.M1")
    assert path.read_bytes() == before
    assert loaded.model.instruments["win"]["channel_period"]["M1"].to == 2000


def test_reset_nested_repairs_when_bad_value_is_only_problem(tmp_path):
    bad = {"from": 500, "to": 100, "step": "10%", "test_zero": False}
    root = make_strategy_root(
        tmp_path,
        user={"instruments": {"win": {"channel_period": {"M1": bad}}}},
    )
    with pytest.raises(SlabError):
        load_config(root, STRATEGY_NAME)
    loaded = reset_value(root, STRATEGY_NAME, "instruments.win.channel_period.M1")
    assert loaded.model.instruments["win"]["channel_period"]["M1"].to == 2000
    assert not user_path(root, STRATEGY_NAME).exists()


def test_manual_user_key_removal_restores_factory(tmp_path):
    root = make_strategy_root(
        tmp_path,
        user={"instruments": {"win": {"channel_period": {"M1": RANGE}}}},
    )
    path = user_path(root, STRATEGY_NAME)
    write_json(path, {})
    loaded = load_config(root, STRATEGY_NAME)
    assert loaded.model.instruments["win"]["channel_period"]["M1"].to == 2000
    assert loaded.fields["instruments"].origin == "factory"
