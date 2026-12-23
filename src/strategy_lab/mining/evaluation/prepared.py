from dataclasses import dataclass, fields, replace

import numpy as np

from strategy_lab.mining.planning.genes import WINDOW_START_GENE
from strategy_lab.mining.planning.rounds import Round
from strategy_lab.mining.evaluation.signal_cache import (
    ResampledCandles,
    SignalCache,
    freeze_array,
)
from strategy_lab.mining.planning.time_value import minutes_value
from trading_core.candles.model import Candles
from trading_core.contracts.errors import ContractError
from trading_core.contracts.strategy import Strategy
from trading_core.engine.fast import FastMarket, market_from_arrays
from trading_core.engine.regions_inputs import RegionMarket
from trading_core.engine.regions_grid import (
    RegionGrid,
    prepare_bars,
    prepare_grid,
)
from trading_core.engine.timeframe import check_sorted_ts, resample
from trading_core.instruments.model import Instrument

SHARED_GRID_FIELDS = (
    "ts",
    "minute",
    "weekday",
    "day_of_bar",
    "close",
    "day_ids",
    "groups",
    "group_masks",
    "weekday_slot",
    "slot_offsets",
    "slot_groups",
)


@dataclass(frozen=True, slots=True)
class PreparedRound:
    strategy: Strategy
    round_item: Round
    instrument: Instrument
    weekdays: tuple[int, ...]
    last_entry_time: int
    forced_close_time: int
    good_region_min_trades: int
    ts: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    days: np.ndarray
    minutes: np.ndarray
    resampled: ResampledCandles
    grids: dict[int, RegionGrid]
    window_starts: tuple[int, ...]
    sessions: np.ndarray
    region_market: RegionMarket
    fast_market: FastMarket
    signal_cache: SignalCache


def _columns(candles):
    ts = np.ascontiguousarray(candles.ts)
    if ts.dtype != np.dtype("datetime64[us]"):
        ts = np.ascontiguousarray(ts.astype("datetime64[us]"))
    ts = freeze_array(ts)
    columns = [
        freeze_array(np.ascontiguousarray(getattr(candles, name), dtype=np.int64))
        for name in ("open", "high", "low", "close", "volume")
    ]
    if any(column.shape != ts.shape for column in columns):
        raise ContractError(
            "wrong_length",
            "every candle column must have the same length",
            field="bars",
        )
    check_sorted_ts(ts)
    return ts, columns


def _timeframe_minutes(timeframe):
    if not isinstance(timeframe, str) or not timeframe.startswith("M"):
        raise ValueError("timeframe must look like M followed by minutes")
    return int(timeframe[1:])


def _window_starts(round_item):
    gene = next(
        (item for item in round_item.genes if item.name == WINDOW_START_GENE),
        None,
    )
    if gene is None:
        raise ValueError(f"round has no {WINDOW_START_GENE} gene")
    starts = tuple(dict.fromkeys(minutes_value(value) for value in gene.values))
    if not starts:
        raise ValueError(f"round has no {WINDOW_START_GENE} values")
    return starts


def _resampled(ts, open_, high_, low_, close_, volume_, timeframe, days, minutes):
    if timeframe == 1:
        identity = ts.shape[0] < 2 or bool(
            np.all((days[1:] != days[:-1]) | (minutes[1:] != minutes[:-1]))
        )
        if identity:
            return ResampledCandles(
                timeframe=1,
                count=int(ts.shape[0]),
                open=open_,
                high=high_,
                low=low_,
                close=close_,
                volume=volume_,
                last=np.arange(ts.shape[0], dtype=np.int64),
            )
    grouped, last = resample(ts, open_, high_, low_, close_, volume_, timeframe)
    return ResampledCandles(
        timeframe=timeframe,
        count=int(ts.shape[0]),
        open=np.ascontiguousarray(grouped["open"], dtype=np.int64),
        high=np.ascontiguousarray(grouped["high"], dtype=np.int64),
        low=np.ascontiguousarray(grouped["low"], dtype=np.int64),
        close=np.ascontiguousarray(grouped["close"], dtype=np.int64),
        volume=np.ascontiguousarray(grouped["volume"], dtype=np.int64),
        last=np.ascontiguousarray(last, dtype=np.int64),
    )


def prepare_round(
    candles: Candles,
    strategy: Strategy,
    round_item: Round,
    instrument: Instrument,
    *,
    weekdays,
    last_entry_time,
    forced_close_time,
    time_step_minutes,
    min_weekdays,
    good_region_min_trades,
    signal_cache=None,
):
    ts, columns = _columns(candles)
    open_, high_, low_, close_, volume_ = columns
    weekdays = tuple(sorted(int(day) for day in weekdays))
    times = _window_starts(round_item)
    timeframe = _timeframe_minutes(round_item.timeframe)
    days = freeze_array(
        np.ascontiguousarray(ts.astype("datetime64[D]").astype(np.int64))
    )
    minutes = freeze_array(
        np.ascontiguousarray(ts.astype("datetime64[m]").astype(np.int64) % 1440)
    )
    resampled = _resampled(
        ts, open_, high_, low_, close_, volume_, timeframe, days, minutes
    )
    fast_market = market_from_arrays(
        open_,
        high_,
        low_,
        close_,
        days,
        minutes,
        weekdays,
        int(forced_close_time),
    )
    shared = None
    grids = {}
    sessions = None
    bars = prepare_bars(ts, close_)
    for start in times:
        grid = prepare_grid(
            ts,
            close_,
            start=start,
            last_entry_time=int(last_entry_time),
            forced_close_time=int(forced_close_time),
            step=int(time_step_minutes),
            trading_days=weekdays,
            min_weekdays=int(min_weekdays),
            bars=bars,
        )
        if shared is None:
            shared = {name: getattr(grid, name) for name in SHARED_GRID_FIELDS}
            shared["ts"] = ts
            shared["minute"] = minutes
            shared["weekday"] = fast_market.weekday
            shared["close"] = close_
            sessions = np.ascontiguousarray(grid.day_ids)
        grid = replace(grid, **shared)
        grids[start] = grid
    for start, grid in grids.items():
        updates = {}
        for item in fields(grid):
            value = getattr(grid, item.name)
            if isinstance(value, np.ndarray):
                frozen = freeze_array(value)
                if frozen is not value:
                    updates[item.name] = frozen
        if updates:
            grids[start] = replace(grid, **updates)
    if sessions is not None:
        sessions = freeze_array(np.ascontiguousarray(sessions))
    tick = instrument.tick_in_stored_units
    region_market = RegionMarket(
        price_scale=instrument.price_scale,
        tick=tick,
        point_value=float(instrument.point_value),
        brokerage=float(instrument.brokerage),
        fees=float(instrument.fees),
        slippage=int(instrument.slippage_ticks * tick),
        contracts=1,
    )
    return PreparedRound(
        strategy=strategy,
        round_item=round_item,
        instrument=instrument,
        weekdays=weekdays,
        last_entry_time=int(last_entry_time),
        forced_close_time=int(forced_close_time),
        good_region_min_trades=int(good_region_min_trades),
        ts=ts,
        open=open_,
        high=high_,
        low=low_,
        close=close_,
        volume=volume_,
        days=np.ascontiguousarray(days),
        minutes=np.ascontiguousarray(minutes),
        resampled=resampled,
        grids=grids,
        window_starts=times,
        sessions=sessions,
        region_market=region_market,
        fast_market=fast_market,
        signal_cache=SignalCache(0) if signal_cache is None else signal_cache,
    )
