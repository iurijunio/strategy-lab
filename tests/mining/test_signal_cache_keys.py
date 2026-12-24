from dataclasses import replace

import numpy as np
import pytest
from numba import njit

from strategy_lab.mining.evaluation.signal_cache import (
    ResampledCandles,
    SignalCache,
)
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy
from trading_core.engine.timeframe import resample
from trading_core.instruments.model import Instrument


@njit(nogil=True)
def probe_two(open_, high, low, close, volume, tick, point, level):
    size = close.shape[0]
    long_ = np.zeros(size, dtype=np.bool_)
    short = np.zeros(size, dtype=np.bool_)
    for index in range(size):
        if close[index] > 100 + level and index % 2 == 0:
            long_[index] = True
        elif close[index] < 100 - level and index % 3 == 0:
            short[index] = True
    return long_, short


@njit(nogil=True)
def probe_none(open_, high, low, close, volume, tick, point, level):
    size = close.shape[0]
    return np.zeros(size, dtype=np.bool_), np.zeros(size, dtype=np.bool_)


def make_instrument():
    return Instrument(
        source_folder="PROBE",
        source_symbol="PROBE",
        price_scale=1,
        tick_size=1,
        point_value=1.0,
        currency="USD",
        timezone="UTC",
        clock_offset_minutes=0,
        brokerage=0.0,
        fees=0.0,
        slippage_ticks=0,
        holdout_months=1,
    )


def make_candles():
    day_one = np.datetime64("2026-03-02", "D") + np.arange(540, 660) * np.timedelta64(
        1, "m"
    )
    day_two = np.datetime64("2026-03-03", "D") + np.arange(540, 600) * np.timedelta64(
        1, "m"
    )
    ts = np.concatenate([day_one, day_two]).astype("datetime64[us]")
    count = ts.shape[0]
    close = 100 + ((np.arange(count) * 7) % 13) - 6
    close = close.astype(np.int64)
    return {
        "ts": ts,
        "open": close.copy(),
        "high": close + 1,
        "low": close - 1,
        "close": close,
        "volume": np.ones(count, dtype=np.int64),
    }


def make_strategy(name, signal, own_exit):
    return Strategy(
        name=name,
        label=name,
        params=(
            ParamSpec(
                name="level",
                label="Level",
                kind="signal",
                type="int",
                min=0,
                max=None,
                default=1,
                step=1,
                step_mode="fixed",
            ),
        ),
        warmup=lambda values: int(values["level"]) % 2,
        signal=signal,
        own_exit=own_exit,
    )


def resampled_from(bars, timeframe):
    grouped, last = resample(
        bars["ts"],
        bars["open"],
        bars["high"],
        bars["low"],
        bars["close"],
        bars["volume"],
        timeframe,
    )
    return ResampledCandles(
        timeframe=timeframe,
        count=bars["ts"].shape[0],
        open=np.ascontiguousarray(grouped["open"]),
        high=np.ascontiguousarray(grouped["high"]),
        low=np.ascontiguousarray(grouped["low"]),
        close=np.ascontiguousarray(grouped["close"]),
        volume=np.ascontiguousarray(grouped["volume"]),
        last=np.ascontiguousarray(last, dtype=np.int64),
    )


def test_candle_identity_covers_last_array():
    bars = make_candles()
    instrument = make_instrument()
    strategy = make_strategy("probe_two", probe_two, False)
    resampled = resampled_from(bars, 1)
    other_last = resampled.last.copy()
    other_last[-1] += 1
    changed = replace(resampled, last=other_last)
    assert changed.identity != resampled.identity
    cache = SignalCache.from_megabytes(1)
    first = cache.signals(strategy, {"level": 1}, resampled, instrument)
    second = cache.signals(strategy, {"level": 1}, changed, instrument)
    assert first is not second
    assert len(cache) == 2


def test_replace_resampled_recomputes_identity():
    resampled = resampled_from(make_candles(), 1)
    other_close = resampled.close.copy()
    other_close[0] += 1
    changed = replace(resampled, close=other_close)
    assert changed.identity != resampled.identity
    with pytest.raises(TypeError):
        ResampledCandles(
            timeframe=resampled.timeframe,
            count=resampled.count,
            open=resampled.open,
            high=resampled.high,
            low=resampled.low,
            close=resampled.close,
            volume=resampled.volume,
            last=resampled.last,
            identity=b"supplied",
        )


def test_same_name_different_signals_do_not_share_cache_entries():
    bars = make_candles()
    instrument = make_instrument()
    resampled = resampled_from(bars, 1)
    first_strategy = make_strategy("dup", probe_two, False)
    second_strategy = make_strategy("dup", probe_none, False)
    cache = SignalCache.from_megabytes(1)
    first = cache.signals(first_strategy, {"level": 1}, resampled, instrument)
    second = cache.signals(second_strategy, {"level": 1}, resampled, instrument)
    assert first is not second
    assert len(cache) == 2
    assert first.entry_long.size > 0
    assert second.entry_long.size == 0
    assert second.entry_short.size == 0
    cache.clear()
    assert len(cache) == 0
    assert cache.size_bytes == 0


def test_cache_key_covers_params_and_warmup():
    bars = make_candles()
    instrument = make_instrument()
    resampled = resampled_from(bars, 1)
    base = make_strategy("dup", probe_two, False)
    other_params = replace(
        base,
        params=(replace(base.params[0], label="Other"),),
    )
    other_warmup = replace(base, warmup=lambda values: 1)
    cache = SignalCache.from_megabytes(1)
    cache.signals(base, {"level": 1}, resampled, instrument)
    cache.signals(other_params, {"level": 1}, resampled, instrument)
    cache.signals(other_warmup, {"level": 1}, resampled, instrument)
    assert len(cache) == 3
