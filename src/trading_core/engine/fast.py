import numpy as np

from trading_core.contracts.errors import ContractError
from trading_core.engine import fast_kernel
from trading_core.engine.fast_types import (
    FastCandidates,
    FastMarket,
    FastPlan,
    FastTrades,
    SignalSet,
    to_signal_set,
)
from trading_core.engine.levels import percent_level, points_level, target_level
from trading_core.engine.rules import check_instrument
from trading_core.engine.timeframe import check_sorted_ts


def _columns(bars):
    ts = np.asarray(bars["ts"])
    columns = [
        np.asarray(bars[name], dtype=np.int64)
        for name in ("open", "high", "low", "close")
    ]
    if any(column.shape != ts.shape for column in columns):
        raise ContractError(
            "wrong_length",
            "every candle column must have the same length",
            field="bars",
        )
    check_sorted_ts(ts)
    return ts, *columns


def _market_from_arrays(
    open_,
    high,
    low,
    close,
    day_id,
    minute,
    weekday,
    weekdays,
    forced_close,
):
    allowed = np.zeros(8, dtype=np.bool_)
    for day in weekdays:
        allowed[day] = True
    day_ok = allowed[weekday]
    is_close = np.zeros(day_id.shape[0], dtype=np.bool_)
    after = np.flatnonzero(day_ok & (minute >= forced_close))
    closed_days = np.empty(0, dtype=np.int64)
    if after.size:
        after_days = day_id[after]
        first = np.flatnonzero(np.append(True, after_days[1:] != after_days[:-1]))
        is_close[after[first]] = True
        closed_days = after_days[first]
    open_days = np.flatnonzero(day_ok)
    if open_days.size:
        open_day_values = day_id[open_days]
        last = np.flatnonzero(
            np.append(open_day_values[1:] != open_day_values[:-1], True)
        )
        last_indices = open_days[last]
        missing = ~np.isin(day_id[last_indices], closed_days)
        is_close[last_indices[missing]] = True
    return FastMarket(
        open=np.ascontiguousarray(open_),
        high=np.ascontiguousarray(high),
        low=np.ascontiguousarray(low),
        close=np.ascontiguousarray(close),
        day_id=np.ascontiguousarray(day_id, dtype=np.int64),
        minute=np.ascontiguousarray(minute, dtype=np.int64),
        weekday=np.ascontiguousarray(weekday, dtype=np.int64),
        day_ok=day_ok,
        is_close=is_close,
    )


def prepare_market(bars, rules):
    ts, open_, high, low, close = _columns(bars)
    day_id = ts.astype("datetime64[D]").astype(np.int64)
    minute = ts.astype("datetime64[m]").astype(np.int64) % 1440
    weekday = ((day_id + 3) % 7) + 1
    return _market_from_arrays(
        open_,
        high,
        low,
        close,
        day_id,
        minute,
        weekday,
        rules.weekdays,
        rules.forced_close,
    )


def market_from_arrays(open_, high, low, close, day_id, minute, weekdays, forced_close):
    weekday = ((day_id + 3) % 7) + 1
    return _market_from_arrays(
        open_,
        high,
        low,
        close,
        day_id,
        minute,
        weekday,
        weekdays,
        forced_close,
    )


def _candidate_entries(indices, allowed, market, start, end):
    if not allowed or indices.size == 0:
        return np.empty(0, dtype=np.int64)
    count = market.day_id.shape[0]
    indices = np.asarray(indices)
    valid = (indices >= 0) & (indices + 1 < count)
    if not bool(np.any(valid)):
        return np.empty(0, dtype=np.int64)
    signal_bars = indices[valid].astype(np.int64, copy=False)
    entry_bars = signal_bars + 1
    signal_minute = market.minute[signal_bars]
    entry_minute = market.minute[entry_bars]
    mask = (
        market.day_ok[signal_bars]
        & (signal_minute >= start)
        & (signal_minute <= end)
        & market.day_ok[entry_bars]
        & (entry_minute >= start)
        & (entry_minute <= end)
        & (market.day_id[entry_bars] == market.day_id[signal_bars])
    )
    return np.ascontiguousarray(entry_bars[mask], dtype=np.int64)


def _candidates_from(signal_set, market, rules):
    allow_long = rules.direction in ("both", "long")
    allow_short = rules.direction in ("both", "short")
    long_entry = _candidate_entries(
        signal_set.entry_long,
        allow_long,
        market,
        rules.entry_start,
        rules.entry_end,
    )
    short_entry = _candidate_entries(
        signal_set.entry_short,
        allow_short,
        market,
        rules.entry_start,
        rules.entry_end,
    )
    if long_entry.size and short_entry.size:
        entry_bars = np.union1d(long_entry, short_entry)
    elif long_entry.size:
        entry_bars = long_entry
    elif short_entry.size:
        entry_bars = short_entry
    else:
        entry_bars = np.empty(0, dtype=np.int64)
    return FastCandidates(long_entry, short_entry, entry_bars)


def find_candidates(signals, market, rules):
    return _candidates_from(to_signal_set(signals), market, rules)


def entry_bound(signals, market, rules):
    return int(find_candidates(signals, market, rules).entry_bars.size)


def build_plan(signals, market, rules, instrument, *, candidates=None):
    check_instrument(rules, instrument)
    signal_set = to_signal_set(signals)
    mode = rules.exit_mode
    if mode == "own_exit":
        if signal_set.exit_long is None or signal_set.exit_short is None:
            raise ContractError(
                "own_exit_unavailable",
                "exit signals are required for exit_mode 'own_exit'",
                field="exit_mode",
            )
        exit_long = signal_set.exit_long
        exit_short = signal_set.exit_short
        reverse = False
    elif mode == "no_signal_exit":
        empty = np.empty(0, dtype=np.int32)
        exit_long = empty
        exit_short = empty.copy()
        reverse = False
    else:
        exit_long = signal_set.entry_short
        exit_short = signal_set.entry_long
        reverse = mode == "reverse"
    if candidates is None:
        candidates = _candidates_from(signal_set, market, rules)
    entries = candidates.entry_bars
    tick = instrument.tick_in_stored_units
    if rules.stop_points is not None:
        value = points_level(rules.stop_points, instrument.price_scale)
        stop_levels = np.full(entries.size, value, dtype=np.int64)
    elif rules.stop_percent is not None:
        stop_levels = percent_level(market.open[entries], rules.stop_percent, tick)
    else:
        stop_levels = np.zeros(entries.size, dtype=np.int64)
    if rules.target_multiple is not None:
        target_levels = target_level(stop_levels, rules.target_multiple, tick)
    else:
        target_levels = np.zeros(entries.size, dtype=np.int64)
    n = market.open.shape[0]
    capacity = int(min(rules.capacity, 2 * n, int(entries.size)))
    return FastPlan(
        long_entry=candidates.long_entry,
        short_entry=candidates.short_entry,
        entry_bars=entries,
        exit_long=exit_long,
        exit_short=exit_short,
        stop_levels=stop_levels,
        target_levels=target_levels,
        reverse=reverse,
        slippage=int(rules.slippage_ticks * tick),
        capacity=capacity,
    )


def execute_fast(signals, bars, rules, instrument, *, market=None, plan=None):
    if market is None:
        market = prepare_market(bars, rules)
    if plan is None:
        plan = build_plan(signals, market, rules, instrument)
    capacity = int(plan.capacity)
    out_entry_i = np.empty(capacity, dtype=np.int64)
    out_exit_i = np.empty(capacity, dtype=np.int64)
    out_side = np.empty(capacity, dtype=np.int64)
    out_entry_px = np.empty(capacity, dtype=np.int64)
    out_exit_px = np.empty(capacity, dtype=np.int64)
    n_trades, overflow = fast_kernel.run(
        market.open,
        market.high,
        market.low,
        market.close,
        market.is_close,
        plan.long_entry,
        plan.short_entry,
        plan.exit_long,
        plan.exit_short,
        plan.entry_bars,
        plan.stop_levels,
        plan.target_levels,
        plan.reverse,
        plan.slippage,
        capacity,
        out_entry_i,
        out_exit_i,
        out_side,
        out_entry_px,
        out_exit_px,
    )
    return FastTrades(
        entry_i=out_entry_i[:n_trades].copy(),
        exit_i=out_exit_i[:n_trades].copy(),
        side=out_side[:n_trades].astype(np.int8),
        entry_px=out_entry_px[:n_trades].copy(),
        exit_px=out_exit_px[:n_trades].copy(),
        overflow=bool(overflow),
    )
