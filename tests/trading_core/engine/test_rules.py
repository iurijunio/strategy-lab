from dataclasses import FrozenInstanceError

import pytest

from trading_core.contracts.errors import ContractError
from trading_core.contracts.strategy import Strategy
from trading_core.engine.rules import Rules, check_instrument, check_strategy
from trading_core.instruments.model import Instrument

CENTS = Instrument(
    source_folder="ALPHA_P",
    source_symbol="ALPHA$P",
    price_scale=100,
    tick_size=0.25,
    point_value=5.0,
    currency="USD",
    timezone="UTC",
    clock_offset_minutes=360,
    brokerage=0.0,
    fees=0.0,
    slippage_ticks=1,
    holdout_months=6,
)


def coarse_instrument():
    return CENTS.model_copy(
        update={
            "source_folder": "BETA_N",
            "source_symbol": "BETA$N",
            "price_scale": 1,
            "tick_size": 5,
            "point_value": 0.2,
            "currency": "BRL",
            "clock_offset_minutes": 0,
        }
    )


def strategy(own_exit=False):
    return Strategy(
        name="sample",
        label="Amostra",
        params=(),
        warmup=lambda values: 0,
        signal=lambda *args: args,
        own_exit=own_exit,
    )


def base_kwargs():
    return {
        "direction": "both",
        "weekdays": (1, 2, 3, 4, 5),
        "entry_start": 540,
        "entry_end": 1020,
        "forced_close": 1050,
        "contracts": 1,
        "exit_mode": "opposite_signal",
        "stop_points": None,
        "stop_percent": None,
        "target_multiple": None,
        "slippage_ticks": 1,
        "capacity": 100,
    }


def expect_error(reason, field, **overrides):
    with pytest.raises(ContractError) as exc:
        Rules(**{**base_kwargs(), **overrides})
    assert (exc.value.reason, exc.value.field) == (reason, field)
    return exc.value


def test_valid_rules_store_fields_and_are_frozen():
    rules = Rules(**base_kwargs())
    assert rules.direction == "both"
    assert rules.weekdays == (1, 2, 3, 4, 5)
    assert rules.entry_start == 540
    assert rules.entry_end == 1020
    assert rules.forced_close == 1050
    assert rules.contracts == 1
    assert rules.exit_mode == "opposite_signal"
    assert rules.stop_points is None
    assert rules.stop_percent is None
    assert rules.target_multiple is None
    assert rules.slippage_ticks == 1
    assert rules.capacity == 100
    with pytest.raises(FrozenInstanceError):
        rules.contracts = 2
    assert Rules(**{**base_kwargs(), "weekdays": [5, 1, 3]}).weekdays == (1, 3, 5)


@pytest.mark.parametrize(
    "overrides",
    [
        {"stop_points": 5},
        {"stop_percent": 0.5},
        {"stop_points": 5, "target_multiple": 2.0},
        {"stop_percent": 0.25, "target_multiple": 1.5},
    ],
)
def test_supported_stop_and_target_combinations(overrides):
    rules = Rules(**{**base_kwargs(), **overrides})
    assert rules.stop_points == overrides.get("stop_points")
    assert rules.stop_percent == overrides.get("stop_percent")
    assert rules.target_multiple == overrides.get("target_multiple")


@pytest.mark.parametrize(
    "mode,direction,own_exit",
    [
        ("opposite_signal", "both", False),
        ("no_signal_exit", "long", False),
        ("reverse", "both", False),
        ("own_exit", "short", True),
    ],
)
def test_supported_exit_modes(mode, direction, own_exit):
    rules = Rules(**{**base_kwargs(), "exit_mode": mode, "direction": direction})
    check_strategy(rules, strategy(own_exit=own_exit))
    assert (rules.exit_mode, rules.direction) == (mode, direction)


@pytest.mark.parametrize("direction", ["long", "short"])
def test_reverse_requires_both_directions(direction):
    expect_error(
        "reverse_requires_both", "exit_mode", exit_mode="reverse", direction=direction
    )


def test_target_and_both_stop_kinds_refused():
    expect_error("target_without_stop", "target_multiple", target_multiple=2.0)
    expect_error("multiple_stops", "stop_points", stop_points=5, stop_percent=0.5)


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("stop_points", 0, "stop_not_positive"),
        ("stop_points", -5, "stop_not_positive"),
        ("stop_points", True, "boolean_value"),
        ("stop_points", 1.5, "not_integer"),
        ("stop_points", float("nan"), "not_finite"),
        ("stop_points", float("inf"), "not_finite"),
        ("stop_percent", 0, "stop_not_positive"),
        ("stop_percent", -0.1, "stop_not_positive"),
        ("stop_percent", False, "boolean_value"),
        ("stop_percent", "0.5", "wrong_type"),
        ("stop_percent", float("nan"), "not_finite"),
    ],
)
def test_invalid_stop_values_refused(field, value, reason):
    expect_error(reason, field, **{field: value})


@pytest.mark.parametrize(
    "value,reason",
    [
        (0, "target_not_positive"),
        (-2, "target_not_positive"),
        (True, "boolean_value"),
        (float("nan"), "not_finite"),
        ("2", "wrong_type"),
    ],
)
def test_invalid_target_multiple_refused(value, reason):
    expect_error(reason, "target_multiple", stop_points=5, target_multiple=value)


def test_stop_points_must_be_instrument_tick_multiple():
    check_instrument(Rules(**{**base_kwargs(), "stop_points": 5}), coarse_instrument())
    bad = Rules(**{**base_kwargs(), "stop_points": 3})
    with pytest.raises(ContractError) as exc:
        check_instrument(bad, coarse_instrument())
    assert (exc.value.reason, exc.value.field) == ("stop_not_on_tick", "stop_points")


def test_cents_instrument_tick_and_stored_clock_values_accepted():
    assert CENTS.tick_in_stored_units == 25
    assert CENTS.clock_offset_minutes == 360
    rules = Rules(
        **{
            **base_kwargs(),
            "entry_start": 600,
            "entry_end": 900,
            "forced_close": 960,
            "stop_points": 1,
        }
    )
    check_instrument(rules, CENTS)
    check_instrument(
        Rules(**{**base_kwargs(), "stop_percent": 0.5}), coarse_instrument()
    )
    check_instrument(Rules(**base_kwargs()), coarse_instrument())


@pytest.mark.parametrize(
    "weekdays,reason",
    [
        ([], "empty_weekdays"),
        ([1, 2, 2], "duplicate_weekday"),
        ([1, 8], "out_of_range"),
        ([True], "boolean_value"),
        ([1.5], "not_integer"),
        ("12345", "wrong_type"),
        (None, "wrong_type"),
    ],
)
def test_invalid_weekdays_refused(weekdays, reason):
    expect_error(reason, "weekdays", weekdays=weekdays)


def test_window_order_refused_and_close_equal_end_accepted():
    expect_error("end_before_start", "entry_end", entry_start=1030)
    expect_error("close_before_end", "forced_close", forced_close=1019)
    rules = Rules(**{**base_kwargs(), "entry_start": 1020, "forced_close": 1020})
    assert rules.forced_close == rules.entry_end


@pytest.mark.parametrize(
    "overrides,field,reason",
    [
        ({"entry_start": -1}, "entry_start", "out_of_range"),
        ({"entry_start": 1440, "entry_end": 1440}, "entry_start", "out_of_range"),
        ({"entry_end": 1440}, "entry_end", "out_of_range"),
        ({"forced_close": 1440}, "forced_close", "out_of_range"),
        ({"forced_close": -1}, "forced_close", "out_of_range"),
        ({"entry_start": 9.5}, "entry_start", "not_integer"),
    ],
)
def test_minutes_outside_day_or_wrong_type_refused(overrides, field, reason):
    expect_error(reason, field, **overrides)


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("contracts", 0, "out_of_range"),
        ("contracts", -1, "out_of_range"),
        ("contracts", True, "boolean_value"),
        ("capacity", 0, "out_of_range"),
        ("capacity", -5, "out_of_range"),
        ("capacity", True, "boolean_value"),
        ("slippage_ticks", -1, "out_of_range"),
        ("slippage_ticks", 1.0, "not_integer"),
    ],
)
def test_contracts_capacity_and_slippage_refused(field, value, reason):
    expect_error(reason, field, **{field: value})


def test_zero_slippage_ticks_accepted():
    assert Rules(**{**base_kwargs(), "slippage_ticks": 0}).slippage_ticks == 0


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("direction", "up", "unknown_value"),
        ("direction", 1, "wrong_type"),
        ("exit_mode", "hold", "unknown_value"),
        ("exit_mode", None, "wrong_type"),
    ],
)
def test_unknown_direction_or_exit_mode_refused(field, value, reason):
    expect_error(reason, field, **{field: value})


@pytest.mark.parametrize("name", ["limits", "protections", "limit", "grid"])
def test_unsupported_features_are_unknown_rules(name):
    with pytest.raises(ContractError) as exc:
        Rules(**{**base_kwargs(), name: True})
    assert (exc.value.reason, exc.value.field) == ("unknown_value", name)


def test_own_exit_requires_strategy_declaration():
    rules = Rules(**{**base_kwargs(), "exit_mode": "own_exit"})
    check_strategy(rules, strategy(own_exit=True))
    with pytest.raises(ContractError) as exc:
        check_strategy(rules, strategy(own_exit=False))
    error = exc.value
    assert (error.reason, error.field, error.strategy) == (
        "own_exit_not_declared",
        "exit_mode",
        "sample",
    )
