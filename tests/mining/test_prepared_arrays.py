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


def prepare(candles):
    return prepare_round(
        candles,
        probe_strategy(),
        probe_round(),
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=600,
        forced_close_time=600,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=SignalCache(0),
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
        assert getattr(candles, name).flags.writeable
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
