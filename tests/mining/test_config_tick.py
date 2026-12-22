import json
import shutil
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import factory_path, project_root, user_path
from strategy_lab.errors import SlabError


def write_json(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def defaults_root(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    shutil.copytree(
        project_root() / "configs" / "defaults", root / "configs" / "defaults"
    )
    return root


def expect_error(func, *args, code, file, field):
    with pytest.raises(SlabError) as info:
        func(*args)
    error = info.value
    assert (error.code, error.file, error.field) == (code, file, field)
    assert error.message and error.hint
    return error


def test_stop_points_from_not_on_tick_refused(tmp_path):
    root = defaults_root(tmp_path)
    write_json(
        user_path(root, "instruments/win"),
        {"stop_points": {"default": {"from": 101, "to": 1400, "step": "25%"}}},
    )
    expect_error(
        load_config,
        root,
        "instruments/win",
        code="config_invalid_value",
        file="configs/instruments/win.json",
        field="stop_points.default.from",
    )


def test_stop_points_to_not_on_tick_refused(tmp_path):
    root = defaults_root(tmp_path)
    write_json(
        user_path(root, "instruments/win"),
        {"stop_points": {"default": {"from": 100, "to": 1401, "step": "25%"}}},
    )
    expect_error(
        load_config,
        root,
        "instruments/win",
        code="config_invalid_value",
        file="configs/instruments/win.json",
        field="stop_points.default.to",
    )


@pytest.mark.parametrize("step", [7, 7.5, 2.5])
def test_stop_points_fixed_step_not_on_tick_refused(step, tmp_path):
    root = defaults_root(tmp_path)
    write_json(
        user_path(root, "instruments/win"),
        {"stop_points": {"default": {"from": 100, "to": 130, "step": step}}},
    )
    expect_error(
        load_config,
        root,
        "instruments/win",
        code="config_invalid_value",
        file="configs/instruments/win.json",
        field="stop_points.default.step",
    )


def test_stop_points_fixed_step_on_tick_accepted(tmp_path):
    root = defaults_root(tmp_path)
    write_json(
        user_path(root, "instruments/win"),
        {"stop_points": {"default": {"from": 100, "to": 130, "step": 10}}},
    )
    loaded = load_config(root, "instruments/win")
    assert loaded.model.stop_points["default"].step == 10


def test_stop_points_on_fractional_tick_accepted(tmp_path):
    root = defaults_root(tmp_path)
    win = json.loads(factory_path(root, "instruments/win").read_text(encoding="utf-8"))
    sheet = {
        **win,
        "source_folder": "ALPHA_N",
        "source_symbol": "ALPHA$N",
        "price_scale": 100,
        "tick_size": 0.25,
        "point_value": 2.5,
        "timeframes": ["M5"],
        "stop_points": {
            "default": {"from": 1, "to": 10, "step": "25%"},
            "M5": {"from": 1.25, "to": 5, "step": "25%"},
        },
    }
    write_json(factory_path(root, "instruments/alpha"), sheet)
    loaded = load_config(root, "instruments/alpha")
    assert loaded.model.stop_points["default"].from_ == 1
    assert loaded.model.stop_points["default"].to == 10
    assert loaded.model.stop_points["M5"].from_ == 1.25
