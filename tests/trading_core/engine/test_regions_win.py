from datetime import date
from pathlib import Path

import numpy as np
import pytest

from trading_core.candles.source import read_source
from trading_core.engine.regions import (
    evaluate_trades,
    market_from_rules,
    prepare_grid,
    region_trade_nets_from_trades,
)
from trading_core.engine.rules import Rules
from trading_core.engine.run import run_strategy
from trading_core.instruments.model import Instrument
from trading_core.strategies.channel_breakout import strategy

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "data" / "source" / "WIN_N"
INSTRUMENT = Instrument(
    source_folder="WIN_N",
    source_symbol="WIN$N",
    price_scale=1,
    tick_size=5,
    point_value=0.20,
    currency="BRL",
    timezone="America/Sao_Paulo",
    clock_offset_minutes=0,
    brokerage=0.50,
    fees=0.27,
    slippage_ticks=1,
    holdout_months=6,
)
START = 540
END = 1080
CLOSE = 1080
STEP = 30
DAYS = (1, 2, 3, 4, 5)
CASES = (
    {
        "tf": "M1",
        "direction": "both",
        "exit_mode": "opposite_signal",
        "values": {"channel_period": 20, "offset_ticks": 1, "min_width_points": 0},
        "stop_points": 100,
        "target_multiple": 2.0,
    },
    {
        "tf": "M1",
        "direction": "long",
        "exit_mode": "no_signal_exit",
        "values": {"channel_period": 200, "offset_ticks": 0, "min_width_points": 500},
        "stop_percent": 0.3,
        "target_multiple": 1.5,
    },
    {
        "tf": "M1",
        "direction": "both",
        "exit_mode": "reverse",
        "values": {"channel_period": 40, "offset_ticks": 2, "min_width_points": 100},
        "stop_points": 250,
        "target_multiple": 3.0,
    },
    {
        "tf": "M2",
        "direction": "short",
        "exit_mode": "opposite_signal",
        "values": {"channel_period": 10, "offset_ticks": 1, "min_width_points": 0},
        "stop_points": 150,
        "target_multiple": 2.0,
    },
    {
        "tf": "M5",
        "direction": "both",
        "exit_mode": "no_signal_exit",
        "values": {"channel_period": 80, "offset_ticks": 3, "min_width_points": 300},
        "stop_percent": 0.5,
        "target_multiple": 4.0,
    },
    {
        "tf": "M7",
        "direction": "both",
        "exit_mode": "reverse",
        "values": {"channel_period": 60, "offset_ticks": 1, "min_width_points": 50},
        "stop_points": 300,
        "target_multiple": 1.5,
    },
    {
        "tf": "M10",
        "direction": "short",
        "exit_mode": "no_signal_exit",
        "values": {"channel_period": 30, "offset_ticks": 0, "min_width_points": 0},
        "stop_points": 100,
        "target_multiple": 2.5,
    },
    {
        "tf": "M15",
        "direction": "both",
        "exit_mode": "opposite_signal",
        "values": {"channel_period": 120, "offset_ticks": 2, "min_width_points": 200},
        "stop_points": 500,
        "target_multiple": 6.0,
    },
    {
        "tf": "M20",
        "direction": "long",
        "exit_mode": "opposite_signal",
        "values": {"channel_period": 15, "offset_ticks": 1, "min_width_points": 0},
        "stop_percent": 0.8,
        "target_multiple": 2.0,
        "slippage_ticks": 0,
    },
    {
        "tf": "M30",
        "direction": "both",
        "exit_mode": "reverse",
        "values": {"channel_period": 50, "offset_ticks": 4, "min_width_points": 400},
        "stop_points": 200,
        "target_multiple": 3.0,
        "contracts": 2,
    },
)


@pytest.fixture(scope="session")
def win_bars():
    paths = sorted(SOURCE.glob("year=*/*.parquet"))
    loaded = read_source(paths, INSTRUMENT, end=date(2026, 6, 18))
    return {
        "ts": loaded.ts,
        "open": loaded.open,
        "high": loaded.high,
        "low": loaded.low,
        "close": loaded.close,
        "volume": loaded.volume,
    }


@pytest.fixture(scope="session")
def win_grid(win_bars):
    return prepare_grid(
        win_bars["ts"],
        win_bars["close"],
        start=START,
        last_entry_time=END,
        forced_close_time=CLOSE,
        step=STEP,
        trading_days=DAYS,
        min_weekdays=2,
    )


def make_rules(case, *, weekdays, entry_end, close, capacity):
    values = {
        "direction": case["direction"],
        "weekdays": weekdays,
        "entry_start": START,
        "entry_end": entry_end,
        "forced_close": close,
        "contracts": case.get("contracts", 1),
        "exit_mode": case["exit_mode"],
        "slippage_ticks": case.get("slippage_ticks", 1),
        "capacity": capacity,
        "stop_points": case.get("stop_points"),
        "stop_percent": case.get("stop_percent"),
        "target_multiple": case.get("target_multiple"),
    }
    return Rules(**values)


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


def test_random_regions_match_direct_run_on_win(win_bars, win_grid):
    rng = np.random.default_rng(20261222)
    for case_index, case in enumerate(CASES):
        timeframe = case["tf"]
        tf_minutes = int(timeframe[1:])
        base_rules = make_rules(
            case, weekdays=DAYS, entry_end=END, close=CLOSE, capacity=50000
        )
        base = run_strategy(
            strategy, case["values"], win_bars, tf_minutes, base_rules, INSTRUMENT
        )
        assert not base.overflow, (case_index, case, timeframe)
        market = market_from_rules(INSTRUMENT, base_rules)
        results = evaluate_trades(win_grid, market, base, min_trades=0)
        assert bool(np.all(results.computed))
        pairs = np.arange(results.pair_end.size)
        flat = np.flatnonzero(results.pair_end == results.pair_close)
        chosen = []
        for _ in range(4):
            pair = int(rng.choice(pairs))
            group = int(rng.integers(0, len(results.groups)))
            chosen.append((pair, group))
        chosen.append(
            (
                int(rng.choice(flat)),
                int(rng.integers(0, len(results.groups))),
            )
        )
        selected_checked = False
        for pair, group in chosen:
            entry_end = int(results.pair_end[pair])
            close = int(results.pair_close[pair])
            weekdays = results.groups[group]
            direct_rules = make_rules(
                case,
                weekdays=weekdays,
                entry_end=entry_end,
                close=close,
                capacity=len(base) + 1,
            )
            direct = run_strategy(
                strategy,
                case["values"],
                win_bars,
                tf_minutes,
                direct_rules,
                INSTRUMENT,
            )
            assert not direct.overflow, (case_index, case, timeframe)
            trades, net, drawdown, fr = direct_metrics(
                direct, INSTRUMENT, direct_rules.contracts
            )
            label = (
                f"case={case_index} tf={timeframe} direction={case['direction']} "
                f"mode={case['exit_mode']} end={entry_end} close={close} "
                f"group={weekdays} pair={pair} group_index={group} "
                f"base_trades={len(base)} direct_trades={len(direct)}"
            )
            assert results.trades[pair, group] == trades, label
            assert results.net[pair, group] == net, label
            assert results.drawdown[pair, group] == drawdown, label
            assert results.fr[pair, group] == fr, label
            if not selected_checked:
                net_values, exit_day = region_trade_nets_from_trades(
                    win_grid,
                    market,
                    base,
                    end=entry_end,
                    close=close,
                    weekdays=weekdays,
                )
                direct_days = direct.exit_ts.astype("datetime64[D]").astype(np.int64)
                assert net_values.tolist() == direct.net.tolist(), label
                assert exit_day.tolist() == direct_days.tolist(), label
                selected_checked = True
