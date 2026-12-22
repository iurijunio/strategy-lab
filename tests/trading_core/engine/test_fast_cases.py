import numpy as np
import pytest
from numba.core.caching import NullCache

from trading_core.contracts.errors import ContractError
from trading_core.engine import fast_kernel
from trading_core.engine.fast import execute_fast, to_signal_set
from trading_core.engine.run import Signals, execute


def check_same(actual, expected, bars):
    ts = np.asarray(bars["ts"]).astype("datetime64[us]")
    assert actual.overflow is expected.overflow
    assert actual.entry_i.shape == (len(expected),)
    assert np.array_equal(ts[actual.entry_i], expected.entry_ts)
    assert np.array_equal(ts[actual.exit_i], expected.exit_ts)
    assert np.array_equal(actual.side, expected.side)
    assert np.array_equal(actual.entry_px, expected.entry_price)
    assert np.array_equal(actual.exit_px, expected.exit_price)
    assert actual.entry_i.dtype == np.int64
    assert actual.exit_i.dtype == np.int64


def compare(signals, bars, rules, instrument):
    expected = execute(signals, bars, rules, instrument)
    actual = execute_fast(signals, bars, rules, instrument)
    check_same(actual, expected, bars)
    compact = execute_fast(to_signal_set(signals), bars, rules, instrument)
    check_same(compact, expected, bars)
    return actual


def test_directions_and_long_priority(bars_at, make_signals, make_rules, SIMPLE):
    bars = bars_at([600, 601, 602, 603], [(100, 101, 99, 100)] * 4)
    signals = make_signals(4, entry_long=[0], entry_short=[0])
    for direction, side in (("long", 1), ("short", -1), ("both", 1)):
        rules = make_rules(
            direction=direction,
            weekdays=(1,),
            entry_start=600,
            entry_end=602,
            forced_close=603,
            exit_mode="no_signal_exit",
            capacity=10,
        )
        actual = compare(signals, bars, rules, SIMPLE)
        assert actual.entry_i.tolist() == [1]
        assert actual.exit_i.tolist() == [3]
        assert actual.side.tolist() == [side]


def test_opposite_signal_exits_at_next_open(bars_at, make_signals, make_rules, SIMPLE):
    bars = bars_at(
        [600, 601, 602, 603, 604, 605],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (110, 111, 109, 110),
            (100, 101, 99, 100),
            (100, 101, 99, 100),
        ],
    )
    signals = make_signals(6, entry_long=[0], entry_short=[2])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=605,
        forced_close=606,
        exit_mode="opposite_signal",
        capacity=10,
    )
    actual = compare(signals, bars, rules, SIMPLE)
    assert actual.entry_i.tolist() == [1]
    assert actual.exit_i.tolist() == [3]
    assert actual.entry_px.tolist() == [101]
    assert actual.exit_px.tolist() == [109]


def test_no_signal_exit_ignores_signals_until_close(
    bars_at, make_signals, make_rules, SIMPLE
):
    bars = bars_at([600, 601, 602, 603, 604, 605], [(100, 101, 99, 100)] * 6)
    signals = make_signals(6, entry_long=[0], entry_short=[1, 2])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=603,
        forced_close=605,
        exit_mode="no_signal_exit",
        capacity=10,
    )
    actual = compare(signals, bars, rules, SIMPLE)
    assert actual.entry_i.tolist() == [1]
    assert actual.exit_i.tolist() == [5]


def test_reverse_exits_and_enters_same_open(bars_at, make_signals, make_rules, SIMPLE):
    bars = bars_at([600, 601, 602, 603, 604, 605, 606, 607], [(100, 101, 99, 100)] * 8)
    signals = make_signals(8, entry_long=[0, 4], entry_short=[2])
    rules = make_rules(
        direction="both",
        weekdays=(1,),
        entry_start=600,
        entry_end=606,
        forced_close=607,
        exit_mode="reverse",
        capacity=10,
    )
    actual = compare(signals, bars, rules, SIMPLE)
    assert actual.entry_i.tolist() == [1, 3, 5]
    assert actual.exit_i.tolist() == [3, 5, 7]
    assert actual.side.tolist() == [1, -1, 1]


def test_reverse_exit_outside_window_does_not_reenter(
    bars_at, make_signals, make_rules, SIMPLE
):
    bars = bars_at([600, 601, 602, 603, 604, 605], [(100, 101, 99, 100)] * 6)
    signals = make_signals(6, entry_long=[0], entry_short=[2])
    rules = make_rules(
        direction="both",
        weekdays=(1,),
        entry_start=600,
        entry_end=601,
        forced_close=603,
        exit_mode="reverse",
        capacity=10,
    )
    actual = compare(signals, bars, rules, SIMPLE)
    assert actual.entry_i.tolist() == [1]
    assert actual.exit_i.tolist() == [3]
    assert actual.side.tolist() == [1]


def test_own_exit_uses_exit_signals(bars_at, make_signals, make_rules, SIMPLE):
    bars = bars_at([600, 601, 602, 603, 604], [(100, 101, 99, 100)] * 5)
    signals = make_signals(5, entry_long=[0], exit_long=[2], exit_short=[1])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=603,
        forced_close=604,
        exit_mode="own_exit",
        capacity=10,
    )
    actual = compare(signals, bars, rules, SIMPLE)
    assert actual.entry_i.tolist() == [1]
    assert actual.exit_i.tolist() == [3]


def test_own_exit_requires_exit_signals(bars_at, make_signals, make_rules, SIMPLE):
    bars = bars_at([600, 601, 602], [(100, 101, 99, 100)] * 3)
    signals = make_signals(3, entry_long=[0])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=601,
        forced_close=602,
        exit_mode="own_exit",
        capacity=10,
    )
    with pytest.raises(ContractError) as info:
        execute_fast(signals, bars, rules, SIMPLE)
    assert (info.value.reason, info.value.field) == (
        "own_exit_unavailable",
        "exit_mode",
    )


def test_stop_points_target_and_stop_priority(
    bars_at, make_signals, make_rules, SIMPLE
):
    bars = bars_at(
        [600, 601, 602, 603],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (100, 112, 94, 108),
            (100, 101, 99, 100),
        ],
    )
    signals = make_signals(4, entry_long=[0])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=602,
        forced_close=603,
        exit_mode="no_signal_exit",
        stop_points=5,
        target_multiple=2.0,
        slippage_ticks=0,
        capacity=10,
    )
    actual = compare(signals, bars, rules, SIMPLE)
    assert actual.exit_i.tolist() == [2]
    assert actual.exit_px.tolist() == [95]
    target_rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=602,
        forced_close=603,
        exit_mode="no_signal_exit",
        stop_points=5,
        target_multiple=2.0,
        slippage_ticks=0,
        capacity=10,
    )
    target_bars = bars_at(
        [600, 601, 602, 603],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (100, 112, 96, 108),
            (100, 101, 99, 100),
        ],
    )
    actual_target = compare(signals, target_bars, target_rules, SIMPLE)
    assert actual_target.exit_i.tolist() == [2]
    assert actual_target.exit_px.tolist() == [110]

    gap_bars = bars_at(
        [600, 601, 602, 603],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (90, 91, 89, 90),
            (100, 101, 99, 100),
        ],
    )
    gap = compare(signals, gap_bars, rules, SIMPLE)
    assert gap.exit_i.tolist() == [2]
    assert gap.exit_px.tolist() == [90]


def test_stop_percent_on_cents_instrument(bars_at, make_signals, make_rules, CENTS):
    bars = bars_at(
        [600, 601, 602, 603],
        [
            (10000, 10010, 9990, 10000),
            (10000, 10010, 9990, 10000),
            (9850, 9900, 9840, 9880),
            (10000, 10010, 9990, 10000),
        ],
    )
    signals = make_signals(4, entry_long=[0])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=602,
        forced_close=603,
        exit_mode="no_signal_exit",
        stop_percent=1.0,
        slippage_ticks=0,
        capacity=10,
    )
    actual = compare(signals, bars, rules, CENTS)
    assert actual.exit_i.tolist() == [2]
    assert actual.exit_px.tolist() == [9850]


def test_slippage_entry_and_exit_both_sides(bars_at, make_signals, make_rules, SIMPLE):
    bars = bars_at(
        [600, 601, 602, 603],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (110, 111, 109, 110),
        ],
    )
    signals = make_signals(4, entry_long=[0], entry_short=[0])
    for direction, side in (("long", 1), ("short", -1)):
        rules = make_rules(
            direction=direction,
            weekdays=(1,),
            entry_start=600,
            entry_end=602,
            forced_close=603,
            exit_mode="no_signal_exit",
            slippage_ticks=2,
            capacity=10,
        )
        actual = compare(signals, bars, rules, SIMPLE)
        assert actual.side.tolist() == [side]
        assert actual.entry_px.tolist() == [100 + side * 2]
        assert actual.exit_px.tolist() == [110 - side * 2]


def test_entry_window_and_forced_close_fallback(
    bars_at, make_signals, make_rules, SIMPLE
):
    bars = bars_at([600, 601, 602, 603], [(100, 101, 99, 100)] * 4)
    early = make_signals(4, entry_long=[0])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=601,
        entry_end=602,
        forced_close=603,
        exit_mode="no_signal_exit",
        capacity=10,
    )
    none = compare(early, bars, rules, SIMPLE)
    assert len(none.entry_i) == 0

    late = make_signals(4, entry_long=[1])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=601,
        forced_close=603,
        exit_mode="no_signal_exit",
        capacity=10,
    )
    none = compare(late, bars, rules, SIMPLE)
    assert len(none.entry_i) == 0

    short_day = bars_at(
        [600, 601, 602],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (100, 103, 99, 102),
        ],
    )
    signals = make_signals(3, entry_long=[0])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=601,
        forced_close=610,
        exit_mode="no_signal_exit",
        capacity=10,
    )
    actual = compare(signals, short_day, rules, SIMPLE)
    assert actual.exit_i.tolist() == [2]
    assert actual.exit_px.tolist() == [101]


def test_missing_days_last_bar_and_disallowed_weekday(
    bars_span, make_signals, make_rules, SIMPLE
):
    rows = [
        ("2026-03-02T09:00", 100, 101, 99, 100),
        ("2026-03-02T09:01", 100, 101, 99, 101),
        ("2026-03-02T09:02", 100, 101, 99, 102),
        ("2026-03-04T09:00", 100, 101, 99, 103),
        ("2026-03-04T09:05", 105, 106, 104, 104),
        ("2026-03-04T09:06", 100, 101, 99, 105),
        ("2026-03-07T09:00", 100, 101, 99, 100),
        ("2026-03-07T09:01", 100, 101, 99, 100),
    ]
    base = np.datetime64("2026-03-02", "D")
    stamps = []
    for text, *_ in rows:
        date_part, time_part = text.split("T")
        hours, minutes = time_part.split(":")
        day_offset = int(
            (np.datetime64(date_part, "D") - base) / np.timedelta64(1, "D")
        )
        stamps.append(
            base
            + np.timedelta64(day_offset, "D")
            + np.timedelta64(int(hours) * 60 + int(minutes), "m")
        )
    bars = bars_span(
        [
            (stamp, values[0], values[1], values[2], values[3])
            for stamp, values in zip(stamps, (row[1:] for row in rows))
        ]
    )
    signals = make_signals(8, entry_long=[2, 3, 6, 7])
    rules = make_rules(
        direction="long",
        weekdays=(1, 2, 3, 4, 5),
        entry_start=540,
        entry_end=570,
        forced_close=570,
        exit_mode="no_signal_exit",
        slippage_ticks=0,
        capacity=10,
    )
    actual = compare(signals, bars, rules, SIMPLE)
    assert actual.entry_i.tolist() == [4]
    assert actual.exit_i.tolist() == [5]


def test_overflow_capacity_matches_execute(bars_at, make_signals, make_rules, SIMPLE):
    bars = bars_at(
        [600, 601, 602, 603, 604, 605, 606, 607, 608, 609], [(100, 101, 99, 100)] * 10
    )
    signals = make_signals(10, entry_long=[0, 2, 4, 6, 8], entry_short=[1, 3, 5, 7])
    small = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=609,
        forced_close=610,
        exit_mode="opposite_signal",
        slippage_ticks=0,
        capacity=1,
    )
    actual = compare(signals, bars, small, SIMPLE)
    assert actual.overflow is True
    assert len(actual.entry_i) == 1
    large = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=609,
        forced_close=610,
        exit_mode="opposite_signal",
        slippage_ticks=0,
        capacity=100,
    )
    full = compare(signals, bars, large, SIMPLE)
    assert full.overflow is False
    assert len(full.entry_i) == 5


def test_empty_bars_and_empty_signals(
    empty_bars, bars_at, make_signals, make_rules, SIMPLE
):
    rules = make_rules(
        direction="both",
        weekdays=(1,),
        entry_start=600,
        entry_end=602,
        forced_close=603,
        exit_mode="opposite_signal",
        capacity=10,
    )
    bars = empty_bars()
    empty = make_signals(0)
    actual = compare(empty, bars, rules, SIMPLE)
    assert len(actual.entry_i) == 0
    assert actual.overflow is False
    bars = bars_at([600, 601, 602, 603], [(100, 101, 99, 100)] * 4)
    quiet = make_signals(4)
    none = compare(quiet, bars, rules, SIMPLE)
    assert len(none.entry_i) == 0


def test_fast_kernel_compiles_nopython_and_nogil(
    bars_at, make_signals, make_rules, SIMPLE
):
    bars = bars_at([600, 601, 602, 603], [(100, 101, 99, 100)] * 4)
    signals = make_signals(4, entry_long=[0])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=602,
        forced_close=603,
        exit_mode="no_signal_exit",
        capacity=10,
    )
    compare(signals, bars, rules, SIMPLE)
    assert len(fast_kernel.run.nopython_signatures) >= 1
    options = fast_kernel.run.targetoptions
    assert options.get("nopython") is True
    assert options.get("nogil") is True
    assert not options.get("parallel")
    assert not options.get("fastmath")
    assert isinstance(fast_kernel.run._cache, NullCache)
