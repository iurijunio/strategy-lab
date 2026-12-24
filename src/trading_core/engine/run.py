from dataclasses import dataclass

import numpy as np

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import check_number
from trading_core.contracts.strategy import Strategy
from trading_core.contracts.trades import Trades
from trading_core.contracts.values import resolve_values
from trading_core.engine import kernel
from trading_core.engine.levels import percent_level, points_level, target_level
from trading_core.engine.rules import Rules, check_instrument, check_strategy
from trading_core.engine.timeframe import check_sorted_ts, place_signals, resample
from trading_core.instruments.model import Instrument


@dataclass(frozen=True, slots=True)
class Signals:
    entry_long: np.ndarray
    entry_short: np.ndarray
    exit_long: np.ndarray | None = None
    exit_short: np.ndarray | None = None


def _columns(bars, names):
    ts = np.asarray(bars["ts"])
    columns = [np.asarray(bars[name], dtype=np.int64) for name in names]
    if any(column.shape != ts.shape for column in columns):
        raise ContractError(
            "wrong_length",
            "every candle column must have the same length",
            field="bars",
        )
    check_sorted_ts(ts)
    return ts, *columns


def _place(raw, last, count, warmup, strategy_name):
    values = np.asarray(raw, dtype=np.bool_)
    if values.shape != last.shape:
        raise ContractError(
            "wrong_return",
            "every signal array must have one value per candle",
            strategy=strategy_name,
            field="signal",
        )
    if warmup > 0:
        values = values.copy()
        values[:warmup] = False
    return place_signals(values, last, count)


def compute_signals(strategy, values, bars, minutes, instrument):
    resolved = resolve_values(strategy, values)
    named = {param.name: value for param, value in zip(strategy.params, resolved)}
    warmup = strategy.warmup(named)
    check_number(warmup, "int", "warmup", strategy.name)
    if warmup < 0:
        raise ContractError(
            "out_of_range",
            "must be zero or more",
            strategy=strategy.name,
            field="warmup",
        )
    ts, open_, high, low, close, volume = _columns(
        bars, ("open", "high", "low", "close", "volume")
    )
    count = ts.shape[0]
    if count == 0:
        zero = np.zeros(0, dtype=np.bool_)
        if strategy.own_exit:
            return Signals(zero, zero.copy(), zero.copy(), zero.copy())
        return Signals(zero, zero.copy())
    grouped, last = resample(ts, open_, high, low, close, volume, minutes)
    for name in ("open", "high", "low", "close", "volume"):
        grouped[name].flags.writeable = False
    tick = instrument.tick_in_stored_units
    point = int(instrument.price_scale)
    result = strategy.signal(
        grouped["open"],
        grouped["high"],
        grouped["low"],
        grouped["close"],
        grouped["volume"],
        tick,
        point,
        *resolved,
    )
    if strategy.own_exit:
        if len(result) != 4:
            raise ContractError(
                "wrong_return",
                "signal must return four arrays",
                strategy=strategy.name,
                field="signal",
            )
        exit_long = _place(result[2], last, count, warmup, strategy.name)
        exit_short = _place(result[3], last, count, warmup, strategy.name)
    else:
        exit_long = None
        exit_short = None
    return Signals(
        entry_long=_place(result[0], last, count, warmup, strategy.name),
        entry_short=_place(result[1], last, count, warmup, strategy.name),
        exit_long=exit_long,
        exit_short=exit_short,
    )


def execute(signals, bars, rules, instrument):
    check_instrument(rules, instrument)
    ts, open_, high, low, close = _columns(bars, ("open", "high", "low", "close"))
    count = ts.shape[0]
    entry_long = np.asarray(signals.entry_long, dtype=np.bool_)
    entry_short = np.asarray(signals.entry_short, dtype=np.bool_)
    mode = rules.exit_mode
    if mode == "own_exit":
        if signals.exit_long is None or signals.exit_short is None:
            raise ContractError(
                "own_exit_unavailable",
                "exit signals are required for exit_mode 'own_exit'",
                field="exit_mode",
            )
        exit_long = np.asarray(signals.exit_long, dtype=np.bool_)
        exit_short = np.asarray(signals.exit_short, dtype=np.bool_)
        reverse = False
    elif mode == "no_signal_exit":
        exit_long = np.zeros(count, dtype=np.bool_)
        exit_short = exit_long.copy()
        reverse = False
    else:
        exit_long = entry_short
        exit_short = entry_long
        reverse = mode == "reverse"
    if any(
        signal.shape != ts.shape
        for signal in (entry_long, entry_short, exit_long, exit_short)
    ):
        raise ContractError(
            "wrong_length",
            "every signal must have one value per candle",
            field="signals",
        )
    days = ts.astype("datetime64[D]").astype(np.int64)
    minute = ts.astype("datetime64[m]").astype(np.int64) % 1440
    weekday = ((days + 3) % 7) + 1
    allowed = np.zeros(8, dtype=np.bool_)
    for day in rules.weekdays:
        allowed[day] = True
    day_ok = allowed[weekday]
    window = (minute >= rules.entry_start) & (minute <= rules.entry_end) & day_ok
    is_close = np.zeros(count, dtype=np.bool_)
    after = np.flatnonzero(day_ok & (minute >= rules.forced_close))
    closed_days = np.empty(0, dtype=np.int64)
    if after.size:
        after_days = days[after]
        first = np.flatnonzero(np.append(True, after_days[1:] != after_days[:-1]))
        is_close[after[first]] = True
        closed_days = after_days[first]
    open_days = np.flatnonzero(day_ok)
    if open_days.size:
        open_day_values = days[open_days]
        last = np.flatnonzero(
            np.append(open_day_values[1:] != open_day_values[:-1], True)
        )
        last_indices = open_days[last]
        missing = ~np.isin(days[last_indices], closed_days)
        is_close[last_indices[missing]] = True
    tick = instrument.tick_in_stored_units
    if rules.stop_points is not None:
        stop = np.full(
            count,
            points_level(rules.stop_points, instrument.price_scale),
            dtype=np.int64,
        )
    elif rules.stop_percent is not None:
        stop = percent_level(open_, rules.stop_percent, tick)
    else:
        stop = np.zeros(count, dtype=np.int64)
    if rules.target_multiple is not None:
        target = target_level(stop, rules.target_multiple, tick)
    else:
        target = np.zeros(count, dtype=np.int64)
    capacity = rules.capacity
    allocated = min(capacity, 2 * count)
    out_entry_i = np.empty(allocated, dtype=np.int64)
    out_exit_i = np.empty(allocated, dtype=np.int64)
    out_side = np.empty(allocated, dtype=np.int64)
    out_entry_px = np.empty(allocated, dtype=np.int64)
    out_exit_px = np.empty(allocated, dtype=np.int64)
    out_reason = np.empty(allocated, dtype=np.int64)
    out_mae = np.empty(allocated, dtype=np.int64)
    out_mfe = np.empty(allocated, dtype=np.int64)
    out_stop = np.empty(allocated, dtype=np.int64)
    out_target = np.empty(allocated, dtype=np.int64)
    out_ambiguous = np.empty(allocated, dtype=np.int64)
    n_trades, _, overflow = kernel.run(
        open_,
        high,
        low,
        close,
        entry_long,
        entry_short,
        exit_long,
        exit_short,
        window,
        is_close,
        days,
        stop,
        target,
        rules.direction in ("both", "long"),
        rules.direction in ("both", "short"),
        reverse,
        int(rules.slippage_ticks * tick),
        int(allocated),
        out_entry_i,
        out_exit_i,
        out_side,
        out_entry_px,
        out_exit_px,
        out_reason,
        out_mae,
        out_mfe,
        out_stop,
        out_target,
        out_ambiguous,
    )
    entry_i = out_entry_i[:n_trades].copy()
    exit_i = out_exit_i[:n_trades].copy()
    side = out_side[:n_trades].astype(np.int8)
    entry_price = out_entry_px[:n_trades].copy()
    exit_price = out_exit_px[:n_trades].copy()
    contracts = np.full(n_trades, rules.contracts, dtype=np.int64)
    stored_points = side.astype(np.int64) * (exit_price - entry_price)
    points = stored_points.astype(np.float64) / float(instrument.price_scale)
    gross = points * float(instrument.point_value) * contracts
    costs = np.full(
        n_trades,
        (float(instrument.brokerage) + float(instrument.fees)) * rules.contracts * 2,
        dtype=np.float64,
    )
    return Trades(
        entry_ts=np.ascontiguousarray(ts[entry_i].astype("datetime64[us]")),
        exit_ts=np.ascontiguousarray(ts[exit_i].astype("datetime64[us]")),
        side=side,
        entry_price=entry_price,
        exit_price=exit_price,
        contracts=contracts,
        exit_reason=out_reason[:n_trades].astype(np.int8),
        gross=gross,
        costs=costs,
        net=gross - costs,
        ambiguous=out_ambiguous[:n_trades].astype(np.bool_),
        group_id=np.arange(n_trades, dtype=np.int64),
        mae=out_mae[:n_trades].copy(),
        mfe=out_mfe[:n_trades].copy(),
        stop_price=out_stop[:n_trades].copy(),
        target_price=out_target[:n_trades].copy(),
        overflow=bool(overflow),
    )


def run_strategy(strategy, values, bars, minutes, rules, instrument):
    check_strategy(rules, strategy)
    signals = compute_signals(strategy, values, bars, minutes, instrument)
    return execute(signals, bars, rules, instrument)
