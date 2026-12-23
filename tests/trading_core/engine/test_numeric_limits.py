import numpy as np
import pytest

from trading_core.contracts.errors import ContractError
from trading_core.engine.levels import percent_level, points_level, target_level
from trading_core.engine.fast import SignalSet, find_candidates, prepare_market
from trading_core.engine.rules import Rules, check_instrument
from trading_core.engine.run import execute


def base_rules():
    return {
        "direction": "both",
        "weekdays": (1, 2, 3, 4, 5),
        "entry_start": 540,
        "entry_end": 1020,
        "forced_close": 1050,
        "contracts": 1,
        "exit_mode": "opposite_signal",
        "slippage_ticks": 1,
        "capacity": 100,
    }


def expect_rule_error(field, **overrides):
    with pytest.raises(ContractError) as exc:
        Rules(**{**base_rules(), **overrides})
    assert (exc.value.reason, exc.value.field) == ("out_of_range", field)
    return exc.value


@pytest.mark.parametrize(
    "field,value",
    [
        ("contracts", 10**30),
        ("contracts", 2**63),
        ("capacity", 10**30),
        ("capacity", 2**63),
        ("slippage_ticks", 10**30),
        ("slippage_ticks", 2**63),
        ("stop_points", 10**30),
        ("stop_points", 2**63),
        ("stop_percent", 10**400),
        ("target_multiple", 10**400),
    ],
)
def test_rule_value_outside_int64_or_float_refused(field, value):
    overrides = {field: value}
    if field == "target_multiple":
        overrides["stop_points"] = 5
    expect_rule_error(field, **overrides)


def test_contracts_at_int64_max_is_kept():
    rules = Rules(**{**base_rules(), "contracts": 2**63 - 1})
    assert rules.contracts == 2**63 - 1


def test_scaled_stop_points_overflow_refused(SIMPLE, bars_at, make_signals):
    instrument = SIMPLE.model_copy(update={"price_scale": 1000, "tick_size": 1})
    rules = Rules(**{**base_rules(), "stop_points": 9_000_000_000_000_000_000})
    bars = bars_at(
        [600, 601, 602],
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)],
    )
    with pytest.raises(ContractError) as exc:
        execute(make_signals(3, entry_long=[0]), bars, rules, instrument)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "stop_points")


def test_check_instrument_scaled_stop_overflow_refused(SIMPLE):
    instrument = SIMPLE.model_copy(update={"price_scale": 1000, "tick_size": 1})
    rules = Rules(**{**base_rules(), "stop_points": 9_000_000_000_000_000_000})
    with pytest.raises(ContractError) as exc:
        check_instrument(rules, instrument)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "stop_points")


def test_points_level_overflow_refused():
    with pytest.raises(ContractError) as exc:
        points_level(10**30, 100)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "stop_points")


def test_slippage_scaled_overflow_refused(CENTS, bars_at, make_signals):
    rules = Rules(**{**base_rules(), "slippage_ticks": 10**18})
    bars = bars_at(
        [600, 601],
        [(100, 101, 99, 100), (100, 101, 99, 100)],
    )
    with pytest.raises(ContractError) as exc:
        execute(make_signals(2, entry_long=[0]), bars, rules, CENTS)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "slippage_ticks")


def test_check_instrument_slippage_overflow_refused(CENTS):
    rules = Rules(**{**base_rules(), "slippage_ticks": 10**18})
    with pytest.raises(ContractError) as exc:
        check_instrument(rules, CENTS)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "slippage_ticks")


def test_percent_level_float_overflow_refused():
    opens = np.array([1000], dtype=np.int64)
    with pytest.raises(ContractError) as exc:
        percent_level(opens, 1e300, 1)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "stop_percent")
    with pytest.raises(ContractError) as exc:
        percent_level(opens, 1e20, 1)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "stop_percent")


def test_levels_refuse_non_finite_result():
    opens = np.array([1000], dtype=np.int64)
    with pytest.raises(ContractError) as exc:
        percent_level(opens, float("nan"), 1)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "stop_percent")
    stops = np.array([100], dtype=np.int64)
    with pytest.raises(ContractError) as exc:
        target_level(stops, float("inf"), 1)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "target_multiple")


def test_execute_stop_percent_overflow_refused(SIMPLE, bars_at, make_signals):
    bars = bars_at(
        [600, 601, 602],
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)],
    )
    rules = Rules(**{**base_rules(), "stop_percent": 1e300})
    with pytest.raises(ContractError) as exc:
        execute(make_signals(3, entry_long=[0]), bars, rules, SIMPLE)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "stop_percent")


def test_target_level_float_overflow_refused():
    stops = np.array([100], dtype=np.int64)
    with pytest.raises(ContractError) as exc:
        target_level(stops, 1e300, 1)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "target_multiple")
    with pytest.raises(ContractError) as exc:
        target_level(stops, 1e20, 1)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "target_multiple")


def test_execute_target_multiple_overflow_refused(SIMPLE, bars_at, make_signals):
    bars = bars_at(
        [600, 601, 602],
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)],
    )
    rules = Rules(**{**base_rules(), "stop_points": 10, "target_multiple": 1e300})
    with pytest.raises(ContractError) as exc:
        execute(make_signals(3, entry_long=[0]), bars, rules, SIMPLE)
    assert (exc.value.reason, exc.value.field) == ("out_of_range", "target_multiple")


def test_large_capacity_does_not_allocate_blindly(SIMPLE, bars_at, make_signals):
    bars = bars_at(
        [600, 601, 602],
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 105, 99, 104)],
    )
    rules = Rules(**{**base_rules(), "capacity": 10**12})
    result = execute(make_signals(3, entry_long=[0]), bars, rules, SIMPLE)
    assert len(result) == 1
    assert result.overflow is False


def test_fast_candidates_ignore_int32_overflow_index():
    ts = np.array(
        [
            np.datetime64("2026-03-02T10:00", "us"),
            np.datetime64("2026-03-02T10:01", "us"),
            np.datetime64("2026-03-02T10:02", "us"),
        ],
        dtype="datetime64[us]",
    )
    bars = {
        "ts": ts,
        "open": np.array([100, 100, 100], dtype=np.int64),
        "high": np.array([101, 101, 101], dtype=np.int64),
        "low": np.array([99, 99, 99], dtype=np.int64),
        "close": np.array([100, 100, 100], dtype=np.int64),
    }
    rules = Rules(
        **{
            **base_rules(),
            "direction": "long",
            "weekdays": (1,),
            "entry_start": 600,
            "entry_end": 602,
            "forced_close": 603,
            "exit_mode": "no_signal_exit",
            "capacity": 10,
        }
    )
    market = prepare_market(bars, rules)
    signals = SignalSet(
        entry_long=np.array([2**31 - 1, 0], dtype=np.int32),
        entry_short=np.empty(0, dtype=np.int32),
    )
    candidates = find_candidates(signals, market, rules)
    assert candidates.long_entry.tolist() == [1]
