from collections import OrderedDict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import threading

import numpy as np

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.line_trades import same_numbers, stored_numbers
from strategy_lab.mining.evaluation.signal_cache import (
    ResampledCandles,
    compute_compact_signals,
)
from strategy_lab.mining.files.results_options import WEEKDAYS
from strategy_lab.mining.files.round_files import parse_round_key
from strategy_lab.mining.planning.time_value import minutes_value
from trading_core.candles.model import Candles
from trading_core.contracts.errors import ContractError
from trading_core.contracts.values import resolve_values
from trading_core.engine import fast
from trading_core.engine.function_check import check_signal
from trading_core.engine.regions_inputs import market_from_rules
from trading_core.engine.rules import Rules
from trading_core.engine.timeframe import resample

MARKET_CACHE_SIZE = 16


class _MarketCache:
    def __init__(self, limit: int = MARKET_CACHE_SIZE):
        self._limit = max(1, int(limit))
        self._lock = threading.Lock()
        self._items: OrderedDict = OrderedDict()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def get_or_build(self, key, build):
        with self._lock:
            existing = self._items.get(key)
            if existing is not None:
                self._items.move_to_end(key)
                return existing
        value = build()
        with self._lock:
            existing = self._items.get(key)
            if existing is not None:
                self._items.move_to_end(key)
                return existing
            self._items[key] = value
            while len(self._items) > self._limit:
                self._items.popitem(last=False)
            return value


def _check(stop_check):
    if stop_check is not None:
        stop_check()


def _bars(candles):
    return {
        "ts": candles.ts,
        "open": candles.open,
        "high": candles.high,
        "low": candles.low,
        "close": candles.close,
        "volume": candles.volume,
    }


def _resampled(bars, minutes):
    grouped, last = resample(
        bars["ts"],
        bars["open"],
        bars["high"],
        bars["low"],
        bars["close"],
        bars["volume"],
        minutes,
    )
    return ResampledCandles(
        timeframe=minutes,
        count=int(grouped["open"].shape[0]),
        open=np.ascontiguousarray(grouped["open"], dtype=np.int64),
        high=np.ascontiguousarray(grouped["high"], dtype=np.int64),
        low=np.ascontiguousarray(grouped["low"], dtype=np.int64),
        close=np.ascontiguousarray(grouped["close"], dtype=np.int64),
        volume=np.ascontiguousarray(grouped["volume"], dtype=np.int64),
        last=np.ascontiguousarray(last, dtype=np.int64),
    )


def _values(strategy, line):
    parameters = line["parameters"]
    values = {}
    for param in strategy.params:
        if param.name not in parameters:
            raise SlabError(
                "strategy_invalid",
                f"Strategy '{strategy.name}' needs parameter '{param.name}', "
                "which is missing from the line.",
                "Use the program version that wrote the round.",
            )
        values[param.name] = parameters[param.name]
    return values


def _weekdays(line):
    days = []
    for name in line["weekdays"]:
        if name not in WEEKDAYS:
            raise SlabError(
                "round_file_corrupted",
                f"Line {line.get('id')} has an invalid weekday '{name}'.",
                "Run the round again to store its files.",
            )
        days.append(WEEKDAYS.index(name) + 1)
    return tuple(sorted(days))


def _window_minutes(line):
    window = line["window"]
    return (
        minutes_value(window["start"]),
        minutes_value(window["end"]),
        minutes_value(window["close"]),
    )


def make_rules(line, sheet, capacity):
    (
        _,
        direction,
        stop_type,
        target_type,
        exit_mode,
    ) = parse_round_key(line["round_key"])
    if target_type != "stop_multiple":
        raise SlabError(
            "round_format_unsupported",
            f"Line {line.get('id')} uses target type '{target_type}'.",
            "Use the program version that wrote the round.",
        )
    if stop_type == "points":
        stop_points = line["stop"]
        stop_percent = None
    elif stop_type == "percent":
        stop_points = None
        stop_percent = float(line["stop"])
    else:
        raise SlabError(
            "round_format_unsupported",
            f"Line {line.get('id')} uses stop type '{stop_type}'.",
            "Use the program version that wrote the round.",
        )
    start, end, close = _window_minutes(line)
    return Rules(
        direction=direction,
        weekdays=_weekdays(line),
        entry_start=start,
        entry_end=end,
        forced_close=close,
        contracts=1,
        exit_mode=exit_mode,
        stop_points=stop_points,
        stop_percent=stop_percent,
        target_multiple=float(line["target"]),
        slippage_ticks=sheet.slippage_ticks,
        capacity=capacity,
    )


def _numbers(trades, sheet, rules):
    side = trades.side.astype(np.int64)
    entry_px = trades.entry_px.astype(np.int64)
    exit_px = trades.exit_px.astype(np.int64)
    stored_points = side * (exit_px - entry_px)
    points = stored_points.astype(np.float64) / float(sheet.price_scale)
    gross = points * float(sheet.point_value)
    costs = (float(sheet.brokerage) + float(sheet.fees)) * 2.0
    net = gross - costs
    total = 0.0
    peak = 0.0
    maximum = 0.0
    for value in net.tolist():
        total += value
        if total > peak:
            peak = total
        drawdown = peak - total
        if drawdown > maximum:
            maximum = drawdown
    drawdown = maximum if maximum != 0.0 else market_from_rules(sheet, rules).tick_money
    return {
        "trades": int(net.shape[0]),
        "net": total,
        "drawdown": drawdown,
        "best_fr": total / drawdown,
    }


def _recompute_one(
    line, strategy, sheet, bars, resampled, day_id, minute, market_cache
):
    values = _values(strategy, line)
    resolved = resolve_values(strategy, values)
    signals = compute_compact_signals(strategy, resolved, resampled, sheet)
    base_rules = make_rules(line, sheet, 1)
    key = (base_rules.weekdays, base_rules.forced_close)
    market = market_cache.get_or_build(
        key,
        lambda: fast.market_from_arrays(
            bars["open"],
            bars["high"],
            bars["low"],
            bars["close"],
            day_id,
            minute,
            base_rules.weekdays,
            base_rules.forced_close,
        ),
    )
    candidates = fast.find_candidates(signals, market, base_rules)
    capacity = max(1, int(candidates.entry_bars.size))
    rules = make_rules(line, sheet, capacity)
    plan = fast.build_plan(signals, market, rules, sheet, candidates=candidates)
    trades = fast.execute_fast(signals, bars, rules, sheet, market=market, plan=plan)
    if trades.overflow:
        raise SlabError(
            "internal_error",
            "The line calculation exceeded its trade capacity.",
            "Report this problem with the command you ran.",
        )
    recomputed = _numbers(trades, sheet, rules)
    if not same_numbers(stored_numbers(line), recomputed):
        raise SlabError(
            "recompute_mismatch",
            f"Line '{line['id']}' recomputed numbers differ from the recorded ones.",
            "Start a new search with the current program version.",
            details={
                "line": line["id"],
                "round": int(line["round"]),
                "round_key": line["round_key"],
            },
        )
    entry = trades.entry_i.astype(np.int64)
    side_bit = (trades.side > 0).astype(np.int64)
    keys = ((entry << 1) | side_bit).astype(np.int32)
    return line["id"], np.unique(keys)


def recompute_lines(
    lines,
    strategy,
    sheet,
    candles,
    timeframe,
    cores,
    stop_check=None,
):
    try:
        check_signal(strategy)
    except ContractError as exc:
        raise SlabError(
            "strategy_invalid",
            f"Strategy '{strategy.name}' cannot run: {exc}.",
            "Fix the strategy signal to compile with nopython and nogil, "
            "without parallel, fastmath, disk cache or Python callbacks.",
        ) from None
    bars = _bars(candles)
    resampled = _resampled(bars, int(timeframe[1:]))
    ts = np.asarray(bars["ts"])
    day_id = ts.astype("datetime64[D]").astype(np.int64)
    minute = ts.astype("datetime64[m]").astype(np.int64) % 1440

    market_cache = _MarketCache()

    def compute(line):
        return _recompute_one(
            line,
            strategy,
            sheet,
            bars,
            resampled,
            day_id,
            minute,
            market_cache,
        )

    results = {}
    remaining = list(lines)
    _check(stop_check)
    line_id, keys = compute(remaining[0])
    results[line_id] = keys
    _check(stop_check)
    if not remaining[1:]:
        return results
    workers = max(1, min(int(cores), 4))
    if workers == 1:
        for line in remaining[1:]:
            _check(stop_check)
            line_id, keys = compute(line)
            results[line_id] = keys
            _check(stop_check)
        return results
    iterator = iter(remaining[1:])
    executor = ThreadPoolExecutor(max_workers=workers)
    pending = {}
    try:
        for _ in range(min(workers * 2, len(remaining) - 1)):
            line = next(iterator, None)
            if line is None:
                break
            pending[executor.submit(compute, line)] = line
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                pending.pop(future)
                line_id, keys = future.result()
                results[line_id] = keys
                _check(stop_check)
            while len(pending) < workers * 2:
                line = next(iterator, None)
                if line is None:
                    break
                pending[executor.submit(compute, line)] = line
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
    return results
