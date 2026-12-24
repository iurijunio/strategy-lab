import json
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.models import InstrumentSheet
from strategy_lab.config.paths import factory_path, project_root, user_path
from strategy_lab.errors import SlabError

OLD = {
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
NEW = {
    "timeframes": ["M1", "M5", "M60"],
    "trading_days": ["mon", "fri"],
    "first_entry_time": "09:00",
    "last_entry_time": "17:30",
    "forced_close_time": "18:00",
    "stop_points": {
        "default": {"from": 10, "to": 100, "step": "25%"},
        "M5": {"from": 10, "to": 200, "step": 5},
    },
}
FULL = {**OLD, **NEW}
NAME = "instruments/alpha"
FACTORY_FILE = "configs/defaults/instruments/alpha.json"
USER_FILE = "configs/instruments/alpha.json"


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, bytes):
        path.write_bytes(value)
    elif isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


def make_root(tmp_path, factory=None, user=None) -> Path:
    root = tmp_path / "project"
    (root / "configs" / "defaults").mkdir(parents=True, exist_ok=True)
    if factory is not None:
        if isinstance(factory, dict):
            factory = json.dumps(factory)
        write_json(factory_path(root, NAME), factory)
    if user is not None:
        if isinstance(user, dict):
            user = json.dumps(user)
        write_json(user_path(root, NAME), user)
    return root


def expect_error(func, *args, code, file, field):
    with pytest.raises(SlabError) as info:
        func(*args)
    error = info.value
    assert (error.code, error.file, error.field) == (code, file, field)
    assert error.message and error.hint
    return error


def test_factory_win_sheet_has_search_values(factory_root):
    loaded = load_config(factory_root, "instruments/win")
    assert isinstance(loaded.model, InstrumentSheet)
    model = loaded.model
    assert model.timeframes == [
        "M1",
        "M2",
        "M3",
        "M5",
        "M7",
        "M9",
        "M10",
        "M11",
        "M13",
        "M15",
        "M17",
        "M20",
        "M30",
    ]
    assert model.trading_days == ["mon", "tue", "wed", "thu", "fri"]
    assert model.first_entry_time == "09:00"
    assert model.last_entry_time == "18:00"
    assert model.forced_close_time == "18:00"
    default = model.stop_points["default"]
    assert (default.from_, default.to, default.step) == (100, 1400, "25%")
    assert set(model.stop_points) == {"default"}
    assert all(entry.origin == "factory" for entry in loaded.fields.values())


def test_existing_old_win_user_sheet_still_loads(tmp_path):
    real_factory = factory_path(project_root(), "instruments/win")
    root = tmp_path / "project"
    write_json(
        factory_path(root, "instruments/win"), real_factory.read_text(encoding="utf-8")
    )
    old_user = {
        "source_folder": "WIN_N",
        "source_symbol": "WIN$N",
        "price_scale": 1,
        "tick_size": 5,
        "point_value": 0.20,
        "currency": "BRL",
        "timezone": "America/Sao_Paulo",
        "clock_offset_minutes": 0,
        "brokerage": 0.50,
        "fees": 0.27,
        "slippage_ticks": 1,
        "holdout_months": 8,
    }
    write_json(user_path(root, "instruments/win"), old_user)
    loaded = load_config(root, "instruments/win")
    assert loaded.fields["holdout_months"].value == 8
    assert loaded.fields["holdout_months"].origin == "user"
    assert loaded.model.first_entry_time == "09:00"
    assert loaded.model.stop_points["default"].from_ == 100
    assert loaded.fields["first_entry_time"].origin == "factory"


def test_old_user_only_sheet_without_new_fields_loads(tmp_path):
    root = make_root(tmp_path, factory=None, user=OLD)
    loaded = load_config(root, NAME)
    assert loaded.model.timeframes is None
    assert loaded.model.stop_points is None
    assert loaded.model.tick_size == 0.5


@pytest.mark.parametrize("missing", sorted(NEW))
def test_partial_new_group_refused_naming_missing_field(tmp_path, missing):
    data = {key: value for key, value in FULL.items() if key != missing}
    root = make_root(tmp_path, factory=None, user=data)
    error = expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=missing,
    )
    assert missing in error.message


def test_partial_new_group_in_factory_refused(tmp_path):
    data = {key: value for key, value in FULL.items() if key != "stop_points"}
    root = make_root(tmp_path, factory=data)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=FACTORY_FILE,
        field="stop_points",
    )


@pytest.mark.parametrize(
    "value",
    [
        [],
        ["M1", "M1"],
        ["M0"],
        ["M1441"],
        ["M01"],
        ["m1"],
        ["M1x"],
        ["M"],
        [1],
        ["M" + "1" * 5000],
    ],
)
def test_invalid_timeframes_refused(tmp_path, value):
    root = make_root(tmp_path, user={**FULL, "timeframes": value})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="timeframes",
    )


def test_timeframes_bounds_accepted(tmp_path):
    root = make_root(tmp_path, user={**FULL, "timeframes": ["M1", "M1440"]})
    assert load_config(root, NAME).model.timeframes == ["M1", "M1440"]


@pytest.mark.parametrize(
    "value",
    [[], ["mon", "mon"], ["MON"], ["funday"], ["mon "], [1]],
)
def test_invalid_trading_days_refused(tmp_path, value):
    root = make_root(tmp_path, user={**FULL, "trading_days": value})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="trading_days",
    )


@pytest.mark.parametrize(
    "field", ["first_entry_time", "last_entry_time", "forced_close_time"]
)
@pytest.mark.parametrize(
    "value", ["9:00", "24:00", "12:60", "0900", "09:00:00", "", 900]
)
def test_invalid_times_refused(tmp_path, field, value):
    data = {
        **FULL,
        "first_entry_time": "09:00",
        "last_entry_time": "18:00",
        "forced_close_time": "18:00",
        field: value,
    }
    root = make_root(tmp_path, user=data)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=field,
    )


@pytest.mark.parametrize(
    ("first", "last", "forced", "field"),
    [
        ("09:00", "09:00", "18:00", "last_entry_time"),
        ("09:00", "08:59", "18:00", "last_entry_time"),
        ("09:00", "18:00", "17:59", "forced_close_time"),
    ],
)
def test_time_order_refused(tmp_path, first, last, forced, field):
    data = {
        **FULL,
        "first_entry_time": first,
        "last_entry_time": last,
        "forced_close_time": forced,
    }
    root = make_root(tmp_path, user=data)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=field,
    )


def test_forced_close_equal_to_last_entry_accepted(tmp_path):
    data = {
        **FULL,
        "first_entry_time": "09:00",
        "last_entry_time": "18:00",
        "forced_close_time": "18:00",
    }
    root = make_root(tmp_path, user=data)
    assert load_config(root, NAME).model.forced_close_time == "18:00"


def test_stop_points_per_timeframe_loaded(tmp_path):
    loaded = load_config(make_root(tmp_path, user=FULL), NAME)
    assert loaded.model.stop_points["default"].to == 100
    assert loaded.model.stop_points["M5"].step == 5
    assert loaded.fields["stop_points"].origin == "user"


@pytest.mark.parametrize(
    ("stop_points", "field"),
    [
        ({}, "stop_points.default"),
        ({"M5": {"from": 10, "to": 100, "step": 5}}, "stop_points.default"),
        (
            {
                "default": {"from": 10, "to": 100, "step": 5},
                "bad": {"from": 10, "to": 100, "step": 5},
            },
            "stop_points.bad",
        ),
        (
            {
                "default": {"from": 10, "to": 100, "step": 5},
                "M0": {"from": 10, "to": 100, "step": 5},
            },
            "stop_points.M0",
        ),
        (
            {"default": {"from": 10, "to": 100, "step": 5, "test_zero": False}},
            "stop_points.default.test_zero",
        ),
        ({"default": {"from": 100, "to": 10, "step": 5}}, "stop_points.default.from"),
        (
            {"default": {"from": 0, "to": 100, "step": "25%"}},
            "stop_points.default.from",
        ),
        ({"default": {"from": 10, "to": 100, "step": 0}}, "stop_points.default.step"),
        ({"default": {"from": 10, "to": 100, "step": -5}}, "stop_points.default.step"),
        (
            {"default": {"from": 10, "to": 100, "step": "bad"}},
            "stop_points.default.step",
        ),
        (
            {"default": {"from": 10, "to": 100, "step": "0%"}},
            "stop_points.default.step",
        ),
        ({"default": {"from": 0.25, "to": 100, "step": 5}}, "stop_points.default.from"),
        ({"default": {"from": "10", "to": 100, "step": 5}}, "stop_points.default.from"),
        (
            {"default": {"from": 10, "to": 100, "step": True}},
            "stop_points.default.step",
        ),
    ],
)
def test_stop_points_invalid_refused(tmp_path, stop_points, field):
    root = make_root(tmp_path, user={**FULL, "stop_points": stop_points})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=field,
    )


def test_infinite_stop_points_refused(tmp_path):
    text = json.dumps(FULL).replace('"to": 100', '"to": 1e999')
    root = make_root(tmp_path, user=text)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="stop_points.default.to",
    )
