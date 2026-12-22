from dataclasses import dataclass
import math
import operator
from typing import ClassVar

import numpy as np

from strategy_lab.mining.planning.genes import STOP_GENE, TARGET_GENE, WINDOW_START_GENE
from strategy_lab.mining.evaluation.prepared import PreparedRound
from strategy_lab.mining.planning.time_value import minutes_value
from trading_core.engine.fast import (
    FastTrades,
    build_plan,
    execute_fast,
    find_candidates,
)
from trading_core.engine.regions import (
    RegionResults,
    evaluate_regions,
    region_trade_nets,
)
from trading_core.engine.rules import Rules

PENALTY = -1_000_000_000.0
FLAT_TOLERANCE = 1e-12


@dataclass(frozen=True, slots=True)
class BestRegion:
    start: int
    end: int
    close: int
    weekdays: tuple[int, ...]
    pair: int
    group: int
    trades: int
    net: float
    drawdown: float
    fr: float


@dataclass(frozen=True, slots=True)
class TestResult:
    __test__: ClassVar[bool] = False

    discarded: bool
    bound: int
    score: float
    regions: RegionResults | None
    trades: FastTrades | None
    best: BestRegion | None


def _resolve_genes(round_item, positions):
    try:
        items = tuple(positions)
    except TypeError:
        raise ValueError("positions must be a sequence of integers") from None
    if len(items) != len(round_item.genes):
        raise ValueError("positions must match the round genes")
    choices = {}
    for gene, position in zip(round_item.genes, items):
        try:
            index = operator.index(position)
        except TypeError:
            raise ValueError("gene position must be an integer") from None
        if index < 0 or index >= len(gene.values):
            raise ValueError("gene position is out of range")
        choices[gene.name] = gene.values[index]
    return choices


def _rules_for(prepared, choices, start, signal_set):
    stop_type = prepared.round_item.stop_type
    if stop_type == "points":
        stop_points = choices[STOP_GENE]
        stop_percent = None
    elif stop_type == "percent":
        stop_points = None
        stop_percent = float(choices[STOP_GENE])
    else:
        raise ValueError("unknown stop type")
    if prepared.round_item.target_type != "stop_multiple":
        raise ValueError("unknown target type")
    target_multiple = float(choices[TARGET_GENE])
    count = int(signal_set.entry_long.size + signal_set.entry_short.size)
    return Rules(
        direction=prepared.round_item.direction,
        weekdays=prepared.weekdays,
        entry_start=start,
        entry_end=prepared.last_entry_time,
        forced_close=prepared.forced_close_time,
        contracts=1,
        exit_mode=prepared.round_item.exit_mode,
        stop_points=stop_points,
        stop_percent=stop_percent,
        target_multiple=target_multiple,
        slippage_ticks=prepared.instrument.slippage_ticks,
        capacity=max(1, count),
    )


def evaluate_test(prepared: PreparedRound, positions):
    choices = _resolve_genes(prepared.round_item, positions)
    start = minutes_value(choices[WINDOW_START_GENE])
    if start not in prepared.grids:
        raise ValueError("window start is not prepared")
    values = {param.name: choices[param.name] for param in prepared.strategy.params}
    signal_set = prepared.signal_cache.signals(
        prepared.strategy,
        values,
        prepared.resampled,
        prepared.instrument,
    )
    rules = _rules_for(prepared, choices, start, signal_set)
    candidates = find_candidates(signal_set, prepared.fast_market, rules)
    bound = int(candidates.entry_bars.size)
    minimum = int(prepared.good_region_min_trades)
    if bound < minimum:
        return TestResult(
            discarded=True,
            bound=bound,
            score=PENALTY + bound,
            regions=None,
            trades=None,
            best=None,
        )
    plan = build_plan(
        signal_set,
        prepared.fast_market,
        rules,
        prepared.instrument,
        candidates=candidates,
    )
    trades = execute_fast(
        signal_set,
        None,
        rules,
        prepared.instrument,
        market=prepared.fast_market,
        plan=plan,
    )
    grid = prepared.grids[start]
    regions = evaluate_regions(
        grid,
        prepared.region_market,
        trades.entry_i,
        trades.exit_i,
        trades.side,
        trades.entry_px,
        trades.exit_px,
        min_trades=minimum,
    )
    computed = regions.computed
    if bool(np.any(computed)):
        fr_values = np.where(computed, regions.fr, -np.inf)
        flat = int(np.argmax(fr_values))
        pair, group = divmod(flat, fr_values.shape[1])
        score = float(fr_values[pair, group])
        best = BestRegion(
            start=start,
            end=int(regions.pair_end[pair]),
            close=int(regions.pair_close[pair]),
            weekdays=tuple(regions.groups[group]),
            pair=pair,
            group=group,
            trades=int(regions.trades[pair, group]),
            net=float(regions.net[pair, group]),
            drawdown=float(regions.drawdown[pair, group]),
            fr=float(regions.fr[pair, group]),
        )
    else:
        score = PENALTY + int(regions.trades.max())
        best = None
    return TestResult(
        discarded=False,
        bound=bound,
        score=score,
        regions=regions,
        trades=trades,
        best=best,
    )


def daily_sharpe(prepared: PreparedRound, result: TestResult):
    if result.best is None or result.trades is None:
        return None
    best = result.best
    grid = prepared.grids[best.start]
    trades = result.trades
    nets, exit_days = region_trade_nets(
        grid,
        prepared.region_market,
        trades.entry_i,
        trades.exit_i,
        trades.side,
        trades.entry_px,
        trades.exit_px,
        end=best.end,
        close=best.close,
        weekdays=best.weekdays,
    )
    sessions = prepared.sessions
    if sessions.size < 2:
        return 0.0
    totals = np.zeros(sessions.size, dtype=np.float64)
    if nets.size:
        positions = np.searchsorted(sessions, exit_days)
        np.add.at(totals, positions, nets)
    deviation = float(np.std(totals, ddof=1))
    if deviation <= FLAT_TOLERANCE * float(np.max(np.abs(totals))):
        return 0.0
    return float(np.mean(totals)) / deviation * math.sqrt(252.0)
