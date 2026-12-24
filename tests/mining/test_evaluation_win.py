from concurrent.futures import ThreadPoolExecutor
from datetime import date
import shutil

import numpy as np
import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import project_root
from strategy_lab.mining.evaluation.evaluation import evaluate_test
from strategy_lab.mining.planning.plan import search_plan
from strategy_lab.mining.evaluation.prepared import prepare_round
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from trading_core.candles.source import read_source
from trading_core.engine.regions import evaluate_trades
from trading_core.engine.rules import Rules
from trading_core.engine.run import compute_signals, execute
from trading_core.instruments.model import Instrument
from trading_core.strategies.channel_breakout import strategy

ROOT = project_root()
SOURCE = ROOT / "data" / "source" / "WIN_N"
WEEKDAY = {"mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6, "sun": 7}
ROUND_KEYS = (
    "M5:long:points:stop_multiple:opposite_signal",
    "M30:both:percent:stop_multiple:reverse",
)


def minutes(text):
    hours, rest = text.split(":")
    return int(hours) * 60 + int(rest)


@pytest.fixture(scope="session")
def win_data(tmp_path_factory):
    config_root = tmp_path_factory.mktemp("win_config")
    shutil.copytree(ROOT / "configs" / "defaults", config_root / "configs" / "defaults")
    sheet = load_config(config_root, "instruments/win").model
    instrument = Instrument(
        **{name: getattr(sheet, name) for name in Instrument.model_fields}
    )
    search = load_config(config_root, "search").model
    plan = search_plan(config_root, "channel_breakout", "win")
    paths = sorted(SOURCE.glob("year=*/*.parquet"))
    candles = read_source(paths, instrument, end=date(2026, 6, 18))
    bars = {
        "ts": candles.ts,
        "open": candles.open,
        "high": candles.high,
        "low": candles.low,
        "close": candles.close,
        "volume": candles.volume,
    }
    return {
        "sheet": sheet,
        "instrument": instrument,
        "search": search,
        "plan": plan,
        "rounds": {item.key: item for item in plan.rounds},
        "candles": candles,
        "bars": bars,
    }


def weekdays_of(win_data):
    return tuple(sorted(WEEKDAY[day] for day in win_data["sheet"].trading_days))


def prepare(win_data, round_item, cache=None, min_trades=None):
    search = win_data["search"]
    sheet = win_data["sheet"]
    return prepare_round(
        win_data["candles"],
        strategy,
        round_item,
        win_data["instrument"],
        weekdays=weekdays_of(win_data),
        last_entry_time=minutes(sheet.last_entry_time),
        forced_close_time=minutes(sheet.forced_close_time),
        time_step_minutes=search.time_step_minutes,
        min_weekdays=search.min_weekdays,
        good_region_min_trades=(
            search.good_region_min_trades if min_trades is None else min_trades
        ),
        signal_cache=cache,
    )


def values_for(round_item, positions):
    return {
        gene.name: gene.values[position]
        for gene, position in zip(round_item.genes, positions)
    }


def reference_rules(
    round_item,
    win_data,
    values,
    *,
    end=None,
    close=None,
    weekdays=None,
    capacity=10,
):
    sheet = win_data["sheet"]
    if round_item.stop_type == "points":
        stop_points = int(values["stop"])
        stop_percent = None
    else:
        stop_points = None
        stop_percent = float(values["stop"])
    return Rules(
        direction=round_item.direction,
        weekdays=weekdays_of(win_data) if weekdays is None else weekdays,
        entry_start=minutes(str(values["window_start"])),
        entry_end=minutes(sheet.last_entry_time) if end is None else end,
        forced_close=minutes(sheet.forced_close_time) if close is None else close,
        contracts=1,
        exit_mode=round_item.exit_mode,
        stop_points=stop_points,
        stop_percent=stop_percent,
        target_multiple=float(values["target"]),
        slippage_ticks=win_data["instrument"].slippage_ticks,
        capacity=capacity,
    )


def compact_matches(win_data, prepared, round_item, values):
    params = {param.name: values[param.name] for param in strategy.params}
    expected = compute_signals(
        strategy,
        params,
        win_data["bars"],
        int(round_item.timeframe[1:]),
        win_data["instrument"],
    )
    compact = prepared.signal_cache.signals(
        strategy, params, prepared.resampled, win_data["instrument"]
    )
    assert np.array_equal(compact.entry_long, np.flatnonzero(expected.entry_long))
    assert np.array_equal(compact.entry_short, np.flatnonzero(expected.entry_short))
    assert compact.exit_long is None
    assert compact.exit_short is None
    return expected


@pytest.mark.parametrize("key", ROUND_KEYS)
def test_win_round_matches_execute_and_best_region(win_data, key):
    round_item = win_data["rounds"][key]
    prepared = prepare(win_data, round_item, cache=SignalCache.from_megabytes(32))
    positions = tuple(0 for _ in round_item.genes)
    values = values_for(round_item, positions)
    result = evaluate_test(prepared, positions)
    assert result.discarded is False
    assert result.trades is not None
    expected_signals = compact_matches(win_data, prepared, round_item, values)
    rules = reference_rules(
        round_item,
        win_data,
        values,
        capacity=max(1, result.bound + 1),
    )
    expected = execute(
        expected_signals, win_data["bars"], rules, win_data["instrument"]
    )
    assert expected.overflow is False
    ts = win_data["candles"].ts
    trades = result.trades
    assert trades.overflow is False
    assert len(trades.entry_i) == len(expected)
    assert np.array_equal(ts[trades.entry_i], expected.entry_ts)
    assert np.array_equal(ts[trades.exit_i], expected.exit_ts)
    assert np.array_equal(trades.side, expected.side)
    assert np.array_equal(trades.entry_px, expected.entry_price)
    assert np.array_equal(trades.exit_px, expected.exit_price)
    best = result.best
    assert best is not None
    direct_rules = reference_rules(
        round_item,
        win_data,
        values,
        end=best.end,
        close=best.close,
        weekdays=best.weekdays,
        capacity=max(1, len(expected) + 1),
    )
    direct = execute(
        expected_signals, win_data["bars"], direct_rules, win_data["instrument"]
    )
    assert direct.overflow is False
    total = 0.0
    peak = 0.0
    drawdown = 0.0
    for value in direct.net:
        total += float(value)
        if total > peak:
            peak = total
        fall = peak - total
        if fall > drawdown:
            drawdown = fall
    if drawdown == 0.0:
        instrument = win_data["instrument"]
        drawdown = (
            instrument.tick_in_stored_units
            / instrument.price_scale
            * float(instrument.point_value)
            * direct_rules.contracts
        )
    fr = total / drawdown
    assert best.trades == len(direct)
    assert best.net == total
    assert best.drawdown == drawdown
    assert best.fr == fr
    assert best.end == direct_rules.entry_end
    assert best.close == direct_rules.forced_close
    assert best.weekdays == direct_rules.weekdays


def test_criterion_17_discarded_sample_never_reaches_min_trades(win_data):
    round_item = win_data["rounds"]["M30:long:points:stop_multiple:opposite_signal"]
    prepared = prepare(win_data, round_item, cache=SignalCache.from_megabytes(32))
    names = [gene.name for gene in round_item.genes]
    period_index = names.index("channel_period")
    period_gene = round_item.genes[period_index]
    discarded = []
    for index in range(len(period_gene.values) - 1, -1, -1):
        positions = [0] * len(round_item.genes)
        positions[period_index] = index
        positions = tuple(positions)
        result = evaluate_test(prepared, positions)
        if result.discarded:
            discarded.append((positions, result))
            if len(discarded) == 8:
                break
    assert len(discarded) == 8
    minimum = prepared.good_region_min_trades
    for positions, result in discarded:
        assert result.bound < minimum
        assert result.score == -1e9 + result.bound
        assert result.regions is None
        assert result.trades is None
        values = values_for(round_item, positions)
        expected_signals = compact_matches(win_data, prepared, round_item, values)
        rules = reference_rules(
            round_item,
            win_data,
            values,
            capacity=max(1, result.bound + 1),
        )
        direct = execute(
            expected_signals, win_data["bars"], rules, win_data["instrument"]
        )
        assert direct.overflow is False
        assert len(direct) < minimum
        grid = prepared.grids[minutes(str(values["window_start"]))]
        evaluated = evaluate_trades(
            grid,
            prepared.region_market,
            direct,
            min_trades=0,
        )
        assert int(evaluated.trades.max()) < minimum
        assert int(evaluated.trades.max()) <= len(direct)


def same_array(left, right):
    if left.dtype.kind == "f":
        return np.array_equal(left, right, equal_nan=True)
    return np.array_equal(left, right)


def test_win_m1_prepared_shares_candles_arrays_without_copy(win_data):
    round_item = win_data["rounds"]["M1:long:points:stop_multiple:opposite_signal"]
    candles = win_data["candles"]
    prepared = prepare(win_data, round_item, cache=SignalCache(0))
    for name in ("open", "high", "low", "close", "volume"):
        resampled = getattr(prepared.resampled, name)
        assert np.shares_memory(resampled, getattr(candles, name)), name
        assert not resampled.flags.writeable, name
        assert not getattr(candles, name).flags.writeable, name


def assert_results_equal(left, right):
    assert left.discarded == right.discarded
    assert left.bound == right.bound
    assert left.score == right.score
    assert left.best == right.best
    if left.trades is None:
        assert right.trades is None
    else:
        assert right.trades is not None
        for name in ("entry_i", "exit_i", "side", "entry_px", "exit_px"):
            assert np.array_equal(
                getattr(left.trades, name), getattr(right.trades, name)
            )
        assert left.trades.overflow == right.trades.overflow
    if left.regions is None:
        assert right.regions is None
    else:
        assert right.regions is not None
        for name in (
            "pair_end",
            "pair_close",
            "trades",
            "net",
            "drawdown",
            "fr",
            "computed",
            "weekday_trades",
            "weekday_net",
        ):
            assert same_array(getattr(left.regions, name), getattr(right.regions, name))


def test_same_results_with_one_and_eight_threads(win_data):
    round_item = win_data["rounds"]["M30:both:points:stop_multiple:opposite_signal"]
    prepared = prepare(win_data, round_item, cache=SignalCache(0))
    sample = (
        (0, 0, 0, 0, 0, 0),
        (0, 0, 0, 1, 0, 0),
        (0, 0, 0, 0, 1, 0),
        (0, 0, 0, 0, 0, 1),
        (1, 0, 0, 0, 0, 0),
        (0, 1, 0, 0, 0, 0),
        (0, 0, 1, 0, 0, 0),
        (2, 1, 2, 3, 4, 5),
    )
    single = [evaluate_test(prepared, positions) for positions in sample]
    with ThreadPoolExecutor(max_workers=8) as pool:
        parallel = list(
            pool.map(lambda positions: evaluate_test(prepared, positions), sample)
        )
    for left, right in zip(single, parallel):
        assert_results_equal(left, right)
