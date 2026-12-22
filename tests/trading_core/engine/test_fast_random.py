import numpy as np

from trading_core.engine.fast import execute_fast, to_signal_set
from trading_core.engine.run import Signals, execute
from trading_core.engine.rules import Rules

EXIT_MODES = ("opposite_signal", "no_signal_exit", "reverse", "own_exit")
STOP_KINDS = ("none", "points", "percent")
DIRECTIONS = ("long", "short", "both")


def make_bars(rng, instrument, day_count):
    scale = instrument.price_scale
    tick = instrument.tick_in_stored_units
    base = np.datetime64("2026-03-02", "D")
    previous = int(rng.integers(80, 220)) * scale
    previous = max(tick, (previous // tick) * tick)
    stamps = []
    opens = []
    highs = []
    lows = []
    closes = []
    for offset in range(day_count):
        if offset > 0 and rng.random() < 0.25:
            continue
        count = int(rng.integers(1, 9))
        minutes = np.sort(rng.choice(np.arange(540, 721), size=count, replace=False))
        day = base + np.timedelta64(offset, "D")
        for minute in minutes:
            open_ = max(tick, previous + int(rng.integers(-3, 4)) * tick)
            close = max(tick, open_ + int(rng.integers(-4, 5)) * tick)
            high = max(open_, close) + int(rng.integers(0, 4)) * tick
            low = max(tick, min(open_, close) - int(rng.integers(0, 4)) * tick)
            stamps.append(day + np.timedelta64(int(minute), "m"))
            opens.append(open_)
            highs.append(high)
            lows.append(low)
            closes.append(close)
            previous = close
    ts = np.array(stamps, dtype="datetime64[us]")
    return {
        "ts": ts,
        "open": np.array(opens, dtype=np.int64),
        "high": np.array(highs, dtype=np.int64),
        "low": np.array(lows, dtype=np.int64),
        "close": np.array(closes, dtype=np.int64),
        "volume": np.ones(len(stamps), dtype=np.int64),
    }


def check_same(actual, expected, bars, label):
    ts = np.asarray(bars["ts"]).astype("datetime64[us]")
    assert actual.overflow is expected.overflow, label
    assert actual.entry_i.shape == (len(expected),), label
    assert np.array_equal(ts[actual.entry_i], expected.entry_ts), label
    assert np.array_equal(ts[actual.exit_i], expected.exit_ts), label
    assert np.array_equal(actual.side, expected.side), label
    assert np.array_equal(actual.entry_px, expected.entry_price), label
    assert np.array_equal(actual.exit_px, expected.exit_price), label


def test_random_synthetic_matches_execute(SIMPLE, CENTS):
    rng = np.random.default_rng(20261222)
    total = 0
    for case in range(240):
        instrument = SIMPLE if case % 5 else CENTS
        bars = make_bars(rng, instrument, int(rng.integers(1, 6)))
        n = bars["ts"].shape[0]
        density = float(rng.choice([0.02, 0.05, 0.15, 0.35]))
        entry_long = rng.random(n) < density
        entry_short = rng.random(n) < density
        if not entry_long.any() and not entry_short.any():
            entry_long[int(rng.integers(0, n))] = True
        exit_mode = EXIT_MODES[case % len(EXIT_MODES)]
        direction = (
            DIRECTIONS[(case // len(EXIT_MODES)) % len(DIRECTIONS)]
            if case < 12
            else str(rng.choice(DIRECTIONS))
        )
        if exit_mode == "reverse":
            direction = "both"
        if exit_mode == "own_exit":
            exit_long = rng.random(n) < density
            exit_short = rng.random(n) < density
        else:
            exit_long = None
            exit_short = None
        signals = Signals(
            entry_long=entry_long,
            entry_short=entry_short,
            exit_long=exit_long,
            exit_short=exit_short,
        )
        pool = [1, 2, 3, 4, 5] if rng.random() < 0.7 else [1, 2, 3, 4, 5, 6, 7]
        size = int(rng.integers(1, len(pool) + 1))
        weekdays = tuple(
            sorted(int(item) for item in rng.choice(pool, size=size, replace=False))
        )
        entry_start = int(rng.choice([540, 550, 560, 580, 600]))
        entry_end = entry_start + int(rng.integers(0, 161))
        forced_close = entry_end + int(rng.integers(0, 161))
        stop_kind = STOP_KINDS[case % len(STOP_KINDS)]
        stop_points = None
        stop_percent = None
        if stop_kind == "points":
            stop_points = int(rng.integers(1, 15))
        elif stop_kind == "percent":
            stop_percent = float(rng.choice([0.1, 0.25, 0.5, 1.0]))
        target = (
            None if stop_kind == "none" else rng.choice([None, 0.5, 1.0, 1.5, 2.0, 3.0])
        )
        target_multiple = None if target is None else float(target)
        slippage_ticks = int(rng.choice([0, 1, 2, 3]))
        capacity = int(rng.choice([1, 2, 3, 5, 10, 1000]))
        rules = Rules(
            direction=direction,
            weekdays=weekdays,
            entry_start=entry_start,
            entry_end=entry_end,
            forced_close=forced_close,
            contracts=1,
            exit_mode=exit_mode,
            stop_points=stop_points,
            stop_percent=stop_percent,
            target_multiple=target_multiple,
            slippage_ticks=slippage_ticks,
            capacity=capacity,
        )
        label = (
            f"case={case} direction={direction} exit={exit_mode} "
            f"weekdays={weekdays} window=({entry_start},{entry_end},{forced_close}) "
            f"stop=({stop_points},{stop_percent}) target={target_multiple} "
            f"slippage={slippage_ticks} capacity={capacity} bars={n}"
        )
        expected = execute(signals, bars, rules, instrument)
        actual = execute_fast(signals, bars, rules, instrument)
        check_same(actual, expected, bars, label)
        compact = execute_fast(to_signal_set(signals), bars, rules, instrument)
        check_same(compact, expected, bars, label)
        total += len(expected)
    assert total > 20
