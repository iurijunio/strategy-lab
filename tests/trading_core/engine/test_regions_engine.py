import numpy as np

from trading_core.engine.regions import (
    evaluate_trades,
    market_from_rules,
    prepare_grid,
)
from trading_core.engine.rules import Rules
from trading_core.engine.run import execute


def direct_metrics(trades, instrument, contracts):
    total = 0.0
    peak = 0.0
    drawdown = 0.0
    for value in trades.net:
        total += float(value)
        if total > peak:
            peak = total
        fall = peak - total
        if fall > drawdown:
            drawdown = fall
    if drawdown == 0.0:
        drawdown = (
            instrument.tick_in_stored_units
            / instrument.price_scale
            * float(instrument.point_value)
            * contracts
        )
    return len(trades), total, drawdown, total / drawdown


def region_row(results, end, close, weekdays):
    pairs = np.flatnonzero((results.pair_end == end) & (results.pair_close == close))
    assert pairs.size == 1
    pair = int(pairs[0])
    group = results.groups.index(tuple(weekdays))
    return pair, group


def run_case(
    bars,
    signals,
    instrument,
    base_rules,
    start,
    last_entry,
    forced_close,
    step,
    end,
    close,
    weekdays,
):
    base = execute(signals, bars, base_rules, instrument)
    assert not base.overflow
    grid = prepare_grid(
        bars["ts"],
        bars["close"],
        start=start,
        last_entry_time=last_entry,
        forced_close_time=forced_close,
        step=step,
        trading_days=base_rules.weekdays,
        min_weekdays=1,
    )
    market = market_from_rules(instrument, base_rules)
    evaluated = evaluate_trades(grid, market, base, min_trades=0)
    direct_rules = Rules(
        direction=base_rules.direction,
        weekdays=weekdays,
        entry_start=start,
        entry_end=end,
        forced_close=close,
        contracts=base_rules.contracts,
        exit_mode=base_rules.exit_mode,
        slippage_ticks=base_rules.slippage_ticks,
        capacity=base_rules.capacity,
        stop_points=base_rules.stop_points,
        stop_percent=base_rules.stop_percent,
        target_multiple=base_rules.target_multiple,
    )
    direct = execute(signals, bars, direct_rules, instrument)
    assert not direct.overflow
    pair, group = region_row(evaluated, end, close, weekdays)
    return base, grid, market, evaluated, pair, group, direct


def test_engine_stop_on_close_bar_stays_instead_of_close_cut(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602, 603],
        [
            (100, 101, 99, 100),
            (101, 102, 100, 101),
            (100, 106, 96, 105),
            (100, 101, 99, 100),
        ],
    )
    signals = make_signals(4, entry_long=[0])
    base_rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=602,
        forced_close=603,
        exit_mode="no_signal_exit",
        stop_points=5,
        capacity=10,
    )
    base, _, _, evaluated, pair, group, direct = run_case(
        bars, signals, SIMPLE, base_rules, 600, 602, 603, 1, 602, 602, (1,)
    )
    assert len(base) == 1
    assert int(base.exit_reason[0]) == 0
    assert int(base.exit_price[0]) == 96
    assert evaluated.trades[pair, group] == len(direct) == 1
    assert evaluated.net[pair, group] == -15.0
    assert evaluated.net[pair, group] == direct_metrics(direct, SIMPLE, 1)[1]


def test_engine_signal_at_open_of_close_bar_stays(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602, 603],
        [
            (100, 101, 99, 100),
            (101, 102, 100, 101),
            (150, 151, 149, 110),
            (100, 101, 99, 100),
        ],
    )
    signals = make_signals(4, entry_long=[0], entry_short=[1])
    base_rules = make_rules(
        direction="both",
        weekdays=(1,),
        entry_start=600,
        entry_end=602,
        forced_close=603,
        exit_mode="opposite_signal",
        capacity=10,
    )
    base, _, _, evaluated, pair, group, direct = run_case(
        bars, signals, SIMPLE, base_rules, 600, 602, 603, 1, 602, 602, (1,)
    )
    assert len(base) == 1
    assert int(base.exit_reason[0]) == 2
    assert int(base.exit_price[0]) == 149
    assert evaluated.trades[pair, group] == 1
    assert evaluated.net[pair, group] == 91.0
    assert evaluated.net[pair, group] == direct_metrics(direct, SIMPLE, 1)[1]


def test_engine_day_without_bar_after_close_time_uses_last_bar(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602],
        [(100, 101, 99, 100), (101, 102, 100, 101), (100, 103, 99, 102)],
    )
    signals = make_signals(3, entry_long=[0])
    base_rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=602,
        forced_close=610,
        exit_mode="no_signal_exit",
        capacity=10,
    )
    base, _, _, evaluated, pair, group, direct = run_case(
        bars, signals, SIMPLE, base_rules, 600, 602, 610, 1, 602, 605, (1,)
    )
    assert len(base) == 1
    assert int(base.exit_reason[0]) == 3
    assert int(base.exit_price[0]) == 101
    assert evaluated.trades[pair, group] == 1
    assert evaluated.net[pair, group] == -5.0
    assert evaluated.net[pair, group] == direct_metrics(direct, SIMPLE, 1)[1]


def test_engine_reversal_and_entry_minute_equal_to_end(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at([600, 601, 602, 603, 604, 605], [(100, 101, 99, 100)] * 6)
    signals = make_signals(6, entry_long=[0, 2], entry_short=[1, 3])
    base_rules = make_rules(
        direction="both",
        weekdays=(1,),
        entry_start=600,
        entry_end=603,
        forced_close=605,
        exit_mode="reverse",
        capacity=20,
    )
    base = execute(signals, bars, base_rules, SIMPLE)
    assert len(base) == 3
    entry_minutes = base.entry_ts.astype("datetime64[m]").astype(np.int64) % 1440
    assert entry_minutes.tolist() == [601, 602, 603]
    grid = prepare_grid(
        bars["ts"],
        bars["close"],
        start=600,
        last_entry_time=603,
        forced_close_time=605,
        step=1,
        trading_days=(1,),
        min_weekdays=1,
    )
    market = market_from_rules(SIMPLE, base_rules)
    evaluated = evaluate_trades(grid, market, base, min_trades=0)
    for end in (601, 602, 603):
        for close in range(end, 606):
            direct_rules = Rules(
                direction="both",
                weekdays=(1,),
                entry_start=600,
                entry_end=end,
                forced_close=close,
                contracts=1,
                exit_mode="reverse",
                slippage_ticks=1,
                capacity=20,
            )
            direct = execute(signals, bars, direct_rules, SIMPLE)
            pair, group = region_row(evaluated, end, close, (1,))
            expected = direct_metrics(direct, SIMPLE, 1)
            assert evaluated.trades[pair, group] == expected[0]
            assert evaluated.net[pair, group] == expected[1]
            assert evaluated.drawdown[pair, group] == expected[2]
            assert evaluated.fr[pair, group] == expected[3]
