from dataclasses import fields, replace

import numpy as np
import pytest

from round_support import (
    probe_candles,
    probe_instrument,
    probe_round,
    probe_strategy,
)
from strategy_lab.mining.evaluation.prepared import prepare_round
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from trading_core.candles.model import Candles


def prepare(candles, round_item=None, cache=None):
    return prepare_round(
        candles,
        probe_strategy(),
        probe_round() if round_item is None else round_item,
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=600,
        forced_close_time=600,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=SignalCache(0) if cache is None else cache,
    )


def test_m1_resampled_reuses_prepared_arrays_read_only():
    candles = probe_candles()
    prepared = prepare(candles)
    for name in ("open", "high", "low", "close", "volume"):
        resampled = getattr(prepared.resampled, name)
        source = getattr(prepared, name)
        assert np.shares_memory(resampled, source)
        assert np.shares_memory(resampled, getattr(candles, name))
        assert not resampled.flags.writeable
        assert not getattr(candles, name).flags.writeable
    with pytest.raises(ValueError):
        prepared.resampled.open[0] = 0


def test_m1_resampled_keeps_read_only_caller_arrays_untouched():
    candles = probe_candles()
    for name in ("ts", "open", "high", "low", "close", "volume"):
        getattr(candles, name).flags.writeable = False
    prepared = prepare(candles)
    for name in ("ts", "open", "high", "low", "close", "volume"):
        assert not getattr(candles, name).flags.writeable
    for name in ("open", "high", "low", "close", "volume"):
        assert np.shares_memory(
            getattr(prepared.resampled, name), getattr(candles, name)
        )
        assert not getattr(prepared.resampled, name).flags.writeable


def test_m1_groups_bars_with_same_minute_instead_of_reusing():
    ts = np.array(
        [
            "2026-03-02T09:00:00",
            "2026-03-02T09:00:30",
            "2026-03-02T09:01:00",
        ],
        dtype="datetime64[us]",
    )
    candles = Candles(
        ts=ts,
        open=np.array([100, 101, 102], dtype=np.int64),
        high=np.array([101, 102, 103], dtype=np.int64),
        low=np.array([99, 100, 101], dtype=np.int64),
        close=np.array([100, 102, 102], dtype=np.int64),
        volume=np.array([1, 2, 3], dtype=np.int64),
    )
    prepared = prepare(candles)
    assert prepared.resampled.last.tolist() == [1, 2]
    assert prepared.resampled.close.tolist() == [102, 102]
    assert prepared.resampled.volume.tolist() == [3, 3]
    assert not np.shares_memory(prepared.resampled.open, candles.open)


@pytest.mark.parametrize("timeframe", ["M1", "M5"])
def test_prepare_round_owns_and_freezes_caller_arrays(timeframe):
    candles = probe_candles()
    round_item = replace(probe_round(), timeframe=timeframe)
    cache = SignalCache.from_megabytes(1)
    prepared = prepare(candles, round_item=round_item, cache=cache)
    for name in ("ts", "open", "high", "low", "close", "volume"):
        array = getattr(candles, name)
        assert not array.flags.writeable
        with pytest.raises(ValueError):
            array[0] = array[0]
    for name in ("open", "high", "low", "close", "volume", "last"):
        array = getattr(prepared.resampled, name)
        assert not array.flags.writeable
        with pytest.raises(ValueError):
            array.setflags(write=True)
    first = cache.signals(
        prepared.strategy, {"level": 100}, prepared.resampled, prepared.instrument
    )
    second = cache.signals(
        prepared.strategy, {"level": 100}, prepared.resampled, prepared.instrument
    )
    assert first is second
    assert len(cache) == 1


def test_every_prepared_and_grid_array_is_read_only():
    for timeframe in ("M1", "M5"):
        prepared = prepare(
            probe_candles(), round_item=replace(probe_round(), timeframe=timeframe)
        )
        checked = 0
        for item in fields(prepared):
            value = getattr(prepared, item.name)
            if isinstance(value, np.ndarray):
                assert not value.flags.writeable, (timeframe, item.name)
                checked += 1
        assert checked
        assert prepared.grids
        for start, grid in prepared.grids.items():
            grid_checked = 0
            for item in fields(grid):
                value = getattr(grid, item.name)
                if isinstance(value, np.ndarray):
                    assert not value.flags.writeable, (timeframe, start, item.name)
                    grid_checked += 1
            assert grid_checked


def test_prepared_freezes_owner_of_caller_view():
    candles = probe_candles()
    owner = np.arange(candles.close.shape[0] + 1, dtype=np.int64)
    owner[1:] = candles.close
    view = owner[1:]
    changed = Candles(
        ts=candles.ts,
        open=candles.open,
        high=candles.high,
        low=candles.low,
        close=view,
        volume=candles.volume,
    )
    prepared = prepare(changed)
    assert np.shares_memory(prepared.close, owner)
    assert np.shares_memory(prepared.resampled.close, owner)
    assert not owner.flags.writeable
    assert not view.flags.writeable
    with pytest.raises(ValueError):
        owner[1] = 0


def test_prepared_copies_array_with_writeable_unfreezable_base():
    candles = probe_candles()
    buffer = bytearray(candles.close.tobytes())
    close = np.frombuffer(buffer, dtype=np.int64)
    changed = Candles(
        ts=candles.ts,
        open=candles.open,
        high=candles.high,
        low=candles.low,
        close=close,
        volume=candles.volume,
    )
    prepared = prepare(changed)
    assert not np.shares_memory(prepared.close, close)
    assert not np.shares_memory(prepared.resampled.close, close)
    assert not prepared.close.flags.writeable
    assert not prepared.resampled.close.flags.writeable
    with pytest.raises(ValueError):
        prepared.resampled.close.setflags(write=True)
