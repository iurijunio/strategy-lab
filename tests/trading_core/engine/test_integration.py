from concurrent.futures import ThreadPoolExecutor

import numpy as np

from trading_core.contracts.trades import FIELDS
from trading_core.engine.run import Signals, compute_signals, execute, run_strategy


def test_changing_later_day_candles_keeps_earlier_trades(
    SIMPLE, bars_at, make_rules, make_strategy
):
    def signal(open_, high, low, close, volume, tick, point):
        size = len(close)
        entry_long = np.zeros(size, dtype=np.bool_)
        entry_short = np.zeros(size, dtype=np.bool_)
        for index in range(1, size):
            entry_long[index] = close[index] > close[index - 1]
            entry_short[index] = close[index] < close[index - 1]
        return entry_long, entry_short

    strategy = make_strategy(signal, warmup=lambda values: 1)
    day1 = (
        [600, 601, 602, 603, 604, 605],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 101),
            (101, 102, 100, 101),
            (101, 104, 100, 103),
            (103, 104, 95, 96),
            (96, 97, 94, 95),
        ],
    )
    day2 = (
        [600, 601, 602, 603, 604, 605],
        [
            (200, 201, 199, 200),
            (200, 220, 199, 210),
            (210, 211, 190, 195),
            (195, 230, 194, 225),
            (225, 226, 200, 205),
            (205, 207, 190, 200),
        ],
    )
    first = bars_at(*day1, day="2026-03-02")
    second = bars_at(*day2, day="2026-03-03")
    original_bars = {key: np.concatenate([first[key], second[key]]) for key in first}
    changed_day2 = (
        [600, 601, 602, 603, 604, 605],
        [(250, 251, 249, 250)] * 6,
    )
    changed = bars_at(*changed_day2, day="2026-03-03")
    changed_bars = {key: np.concatenate([first[key], changed[key]]) for key in first}
    rules = make_rules(slippage_ticks=0)
    original_signals = compute_signals(strategy, {}, original_bars, 1, SIMPLE)
    changed_signals = compute_signals(strategy, {}, changed_bars, 1, SIMPLE)
    assert original_signals.entry_long[:6].tolist() == (
        changed_signals.entry_long[:6].tolist()
    )
    assert not np.array_equal(
        original_signals.entry_long[6:], changed_signals.entry_long[6:]
    )
    original = run_strategy(strategy, {}, original_bars, 1, rules, SIMPLE)
    modified = run_strategy(strategy, {}, changed_bars, 1, rules, SIMPLE)
    cutoff = np.datetime64("2026-03-03T00:00", "us")
    original_mask = original.entry_ts < cutoff
    modified_mask = modified.entry_ts < cutoff
    assert int(original_mask.sum()) == 1
    assert int(modified_mask.sum()) == 1
    for name in FIELDS:
        assert np.array_equal(
            getattr(original, name)[original_mask],
            getattr(modified, name)[modified_mask],
        )


def test_threaded_execution_matches_single_thread(SIMPLE, bars_at, make_rules):
    bars = bars_at(
        [600, 601, 602, 603, 604, 605],
        [
            (100, 102, 98, 101),
            (101, 105, 100, 104),
            (104, 108, 103, 107),
            (107, 107, 99, 100),
            (100, 103, 98, 102),
            (102, 106, 101, 105),
        ],
    )
    signals = Signals(
        entry_long=np.array([True, False, False, False, True, False]),
        entry_short=np.array([False, False, True, True, False, False]),
        exit_long=None,
        exit_short=None,
    )
    combinations = []
    for direction in ("both", "long", "short"):
        for stop in (None, 4, 8):
            for target in (None, 1.5):
                if target is not None and stop is None:
                    continue
                for mode in ("opposite_signal", "no_signal_exit"):
                    combinations.append(
                        make_rules(
                            direction=direction,
                            exit_mode=mode,
                            stop_points=stop,
                            target_multiple=target,
                            entry_start=600,
                            entry_end=604,
                            forced_close=605,
                        )
                    )
    combinations.append(
        make_rules(
            exit_mode="reverse",
            stop_points=6,
            target_multiple=2.0,
            entry_start=600,
            entry_end=604,
            forced_close=605,
        )
    )
    expected = [execute(signals, bars, rules, SIMPLE) for rules in combinations]
    assert any(len(item) > 0 for item in expected)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(execute, signals, bars, rules, SIMPLE) for rules in combinations
        ]
        actual = [future.result() for future in futures]
    assert actual == expected
    assert signals.entry_long.tolist() == [True, False, False, False, True, False]
    assert signals.entry_short.tolist() == [False, False, True, True, False, False]
