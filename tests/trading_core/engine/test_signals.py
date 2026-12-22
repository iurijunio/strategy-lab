from dataclasses import FrozenInstanceError

import numpy as np
import pytest

from trading_core.contracts.errors import ContractError
from trading_core.engine.run import compute_signals, run_strategy


def test_compute_signals_passes_arguments_in_order_and_stored_units(
    CENTS, bars_at, make_strategy, param
):
    calls = []

    def signal(open_, high, low, close, volume, tick, point, period, width):
        calls.append((open_, high, low, close, volume, tick, point, period, width))
        return close < 15, close > 15

    params = (
        param("period", "int", 1, 100, 1),
        param("width", "float", 0.0, 10.0, 0.0),
    )
    strategy = make_strategy(signal, params=params)
    bars = bars_at(
        [600, 601, 602, 603, 604, 605],
        [
            (10, 12, 9, 11),
            (11, 15, 10, 12),
            (12, 13, 8, 11),
            (20, 22, 19, 21),
            (21, 25, 20, 22),
            (22, 23, 18, 21),
        ],
    )
    bars["volume"] = np.array([1, 2, 3, 4, 5, 6], dtype=np.int64)
    result = compute_signals(strategy, {"width": 2, "period": 7}, bars, 3, CENTS)
    assert len(calls) == 1
    open_, high, low, close, volume, tick, point, period, width = calls[0]
    assert open_.tolist() == [10, 20]
    assert high.tolist() == [15, 25]
    assert low.tolist() == [8, 18]
    assert close.tolist() == [11, 21]
    assert volume.tolist() == [6, 15]
    assert (tick, point) == (25, 100)
    assert (period, type(period)) == (7, int)
    assert (width, type(width)) == (2.0, float)
    assert result.entry_long.tolist() == [
        False,
        False,
        True,
        False,
        False,
        False,
    ]
    assert result.entry_short.tolist() == [
        False,
        False,
        False,
        False,
        False,
        True,
    ]
    assert result.exit_long is None
    assert result.exit_short is None
    with pytest.raises(FrozenInstanceError):
        result.entry_long = result.entry_long


def test_warmup_suppresses_first_grouped_candles_in_all_arrays(
    SIMPLE, bars_at, make_strategy, param
):
    def signal(open_, high, low, close, volume, tick, point, lookback):
        size = len(close)
        ones = np.ones(size, dtype=np.bool_)
        return ones, ones.copy(), ones.copy(), ones.copy()

    params = (param("lookback", "int", 1, 10, 1),)
    strategy = make_strategy(
        signal,
        params=params,
        warmup=lambda values: values["lookback"],
        own_exit=True,
    )
    bars = bars_at(
        [600, 601, 602, 603, 604, 605],
        [(10, 11, 9, 10)] * 6,
    )
    result = compute_signals(strategy, {"lookback": 1}, bars, 3, SIMPLE)
    expected = [False, False, False, False, False, True]
    assert result.entry_long.tolist() == expected
    assert result.entry_short.tolist() == expected
    assert result.exit_long.tolist() == expected
    assert result.exit_short.tolist() == expected


def test_warmup_counts_grouped_candles_on_m1_axis(SIMPLE, bars_at, make_strategy):
    def signal(open_, high, low, close, volume, tick, point):
        size = len(close)
        ones = np.ones(size, dtype=np.bool_)
        zeros = np.zeros(size, dtype=np.bool_)
        return ones, zeros

    strategy = make_strategy(signal, warmup=lambda values: 2)
    bars = bars_at(
        [600, 601, 602, 603],
        [(10, 11, 9, 10)] * 4,
    )
    result = compute_signals(strategy, {}, bars, 1, SIMPLE)
    assert result.entry_long.tolist() == [False, False, True, True]
    assert result.entry_short.tolist() == [False, False, False, False]


@pytest.mark.parametrize(
    "warmup_value,reason",
    [
        (-1, "out_of_range"),
        (1.5, "not_integer"),
        (1.0, "not_integer"),
        (True, "boolean_value"),
        ("1", "wrong_type"),
        (None, "wrong_type"),
    ],
)
def test_invalid_warmup_is_refused_before_signal(
    warmup_value, reason, SIMPLE, bars_at, make_strategy
):
    def signal(*args):
        raise RuntimeError("signal must not run")

    strategy = make_strategy(signal, warmup=lambda values: warmup_value)
    bars = bars_at([600, 601], [(10, 11, 9, 10), (10, 11, 9, 10)])
    with pytest.raises(ContractError) as exc:
        compute_signals(strategy, {}, bars, 1, SIMPLE)
    error = exc.value
    assert error.reason == reason
    assert error.field == "warmup"
    assert error.strategy == "sample_signal"


def test_invalid_values_are_refused(SIMPLE, bars_at, make_strategy, param):
    def signal(open_, high, low, close, volume, tick, point, period):
        zeros = np.zeros(len(close), dtype=np.bool_)
        return zeros, zeros

    params = (param("period", "int", 1, 100, 1),)
    strategy = make_strategy(signal, params=params)
    bars = bars_at([600, 601], [(10, 11, 9, 10), (10, 11, 9, 10)])
    with pytest.raises(ContractError) as missing:
        compute_signals(strategy, {}, bars, 1, SIMPLE)
    assert (missing.value.reason, missing.value.field) == (
        "missing_value",
        "period",
    )
    with pytest.raises(ContractError) as unknown:
        compute_signals(strategy, {"period": 2, "extra": 1}, bars, 1, SIMPLE)
    assert (unknown.value.reason, unknown.value.field) == (
        "unknown_value",
        "extra",
    )


@pytest.mark.parametrize(
    "own_exit,position", [(False, 0), (False, 1), (True, 2), (True, 3)]
)
@pytest.mark.parametrize("size", [1, 2, 4])
def test_signal_result_of_another_length_is_refused(
    size, own_exit, position, SIMPLE, bars_at, make_strategy
):
    def signal(open_, high, low, close, volume, tick, point):
        arrays = [
            np.zeros(len(close), dtype=np.bool_) for _ in range(4 if own_exit else 2)
        ]
        arrays[position] = np.ones(size, dtype=np.bool_)
        return tuple(arrays)

    strategy = make_strategy(signal, own_exit=own_exit)
    bars = bars_at([600, 601, 602], [(10, 11, 9, 10)] * 3)
    with pytest.raises(ContractError) as exc:
        compute_signals(strategy, {}, bars, 1, SIMPLE)
    error = exc.value
    assert (error.reason, error.field, error.strategy) == (
        "wrong_return",
        "signal",
        "sample_signal",
    )


def test_empty_bars_give_empty_signals_and_trades(
    SIMPLE, empty_bars, make_rules, make_strategy
):
    def signal(*args):
        raise RuntimeError("signal must not run on empty bars")

    strategy = make_strategy(signal, warmup=lambda values: 0)
    empty = empty_bars()
    signals = compute_signals(strategy, {}, empty, 5, SIMPLE)
    assert signals.entry_long.shape == (0,)
    assert signals.entry_short.shape == (0,)
    assert signals.entry_long.dtype == np.bool_
    trades = run_strategy(strategy, {}, empty, 5, make_rules(), SIMPLE)
    assert len(trades) == 0
    assert trades.overflow is False
    assert trades.entry_ts.dtype == np.dtype("datetime64[us]")


def test_own_exit_strategy_uses_only_its_own_exit(
    SIMPLE, bars_at, make_rules, make_strategy
):
    def signal(open_, high, low, close, volume, tick, point):
        size = len(close)
        entry_long = np.zeros(size, dtype=np.bool_)
        entry_short = np.zeros(size, dtype=np.bool_)
        exit_long = np.zeros(size, dtype=np.bool_)
        exit_short = np.zeros(size, dtype=np.bool_)
        entry_long[0] = True
        entry_short[2] = True
        exit_long[3] = True
        return entry_long, entry_short, exit_long, exit_short

    strategy = make_strategy(signal, own_exit=True)
    bars = bars_at(
        [600, 601, 602, 603, 604, 605],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (101, 102, 100, 101),
            (101, 103, 100, 102),
            (110, 111, 109, 110),
            (110, 111, 109, 110),
        ],
    )
    rules = make_rules(exit_mode="own_exit")
    result = run_strategy(strategy, {}, bars, 1, rules, SIMPLE)
    assert len(result) == 1
    assert result.entry_ts.tolist() == [np.datetime64("2026-03-02T10:01", "us")]
    assert result.exit_ts.tolist() == [np.datetime64("2026-03-02T10:04", "us")]
    assert result.exit_price.tolist() == [109]
    assert result.exit_reason.tolist() == [2]


def test_own_exit_requires_strategy_declaration(
    SIMPLE, bars_at, make_rules, make_strategy
):
    def signal(*args):
        raise RuntimeError("signal must not run")

    strategy = make_strategy(signal, own_exit=False)
    bars = bars_at([600, 601], [(10, 11, 9, 10), (10, 11, 9, 10)])
    with pytest.raises(ContractError) as exc:
        run_strategy(strategy, {}, bars, 1, make_rules(exit_mode="own_exit"), SIMPLE)
    error = exc.value
    assert (error.reason, error.field, error.strategy) == (
        "own_exit_not_declared",
        "exit_mode",
        "sample_signal",
    )
