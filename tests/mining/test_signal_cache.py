from concurrent.futures import ThreadPoolExecutor
import threading

import numpy as np
import pytest
from numba import njit

from strategy_lab.mining.evaluation.signal_cache import (
    ResampledCandles,
    SignalCache,
    signal_bytes,
)
from strategy_lab.mining.evaluation.prepared import prepare_round
from round_support import (
    probe_candles,
    probe_instrument,
    probe_round,
    probe_strategy,
)
from trading_core.candles.model import Candles
from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy
from trading_core.engine.fast import SignalSet
from trading_core.engine.run import compute_signals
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
def probe_four(open_, high, low, close, volume, tick, point, level):
    size = close.shape[0]
    long_ = np.zeros(size, dtype=np.bool_)
    short = np.zeros(size, dtype=np.bool_)
    exit_long = np.zeros(size, dtype=np.bool_)
    exit_short = np.zeros(size, dtype=np.bool_)
    for index in range(size):
        if close[index] > 100 + level and index % 2 == 0:
            long_[index] = True
        elif close[index] < 100 - level and index % 3 == 0:
            short[index] = True
        exit_long[index] = close[index] > 101 + level
        exit_short[index] = close[index] < 99 - level
    return long_, short, exit_long, exit_short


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
    return Candles(
        ts=ts,
        open=close.copy(),
        high=close + 1,
        low=close - 1,
        close=close,
        volume=np.ones(count, dtype=np.int64),
    )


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


def bars_from(candles):
    return {
        "ts": candles.ts,
        "open": candles.open,
        "high": candles.high,
        "low": candles.low,
        "close": candles.close,
        "volume": candles.volume,
    }


def resampled_from(candles, timeframe):
    grouped, last = resample(
        candles.ts,
        candles.open,
        candles.high,
        candles.low,
        candles.close,
        candles.volume,
        timeframe,
    )
    return ResampledCandles(
        timeframe=timeframe,
        count=candles.ts.shape[0],
        open=np.ascontiguousarray(grouped["open"]),
        high=np.ascontiguousarray(grouped["high"]),
        low=np.ascontiguousarray(grouped["low"]),
        close=np.ascontiguousarray(grouped["close"]),
        volume=np.ascontiguousarray(grouped["volume"]),
        last=np.ascontiguousarray(last, dtype=np.int64),
    )


def check_equal(result, expected, own_exit):
    assert np.array_equal(result.entry_long, np.flatnonzero(expected.entry_long))
    assert np.array_equal(result.entry_short, np.flatnonzero(expected.entry_short))
    assert result.entry_long.dtype == np.int32
    assert result.entry_short.dtype == np.int32
    if own_exit:
        assert np.array_equal(result.exit_long, np.flatnonzero(expected.exit_long))
        assert np.array_equal(result.exit_short, np.flatnonzero(expected.exit_short))
        assert result.exit_long.dtype == np.int32
        assert result.exit_short.dtype == np.int32
    else:
        assert result.exit_long is None
        assert result.exit_short is None


def test_signal_cache_from_megabytes_uses_1024_times_1024_bytes():
    assert SignalCache.from_megabytes(0).limit_bytes == 0
    assert SignalCache.from_megabytes(1).limit_bytes == 1024 * 1024
    assert SignalCache.from_megabytes(128).limit_bytes == 128 * 1024 * 1024


@pytest.mark.parametrize("timeframe", [1, 5])
@pytest.mark.parametrize("level", [1, 2])
def test_signals_equal_compute_signals(timeframe, level):
    candles = make_candles()
    bars = bars_from(candles)
    instrument = make_instrument()
    resampled = resampled_from(candles, timeframe)
    for strategy in (
        make_strategy("probe_two", probe_two, False),
        make_strategy("probe_four", probe_four, True),
    ):
        cache = SignalCache.from_megabytes(1)
        actual = cache.signals(strategy, {"level": level}, resampled, instrument)
        expected = compute_signals(
            strategy, {"level": level}, bars, timeframe, instrument
        )
        check_equal(actual, expected, strategy.own_exit)
        assert len(cache) == 1
        assert cache.size_bytes <= cache.limit_bytes


def test_signal_index_beyond_int32_is_refused():
    instrument = make_instrument()
    strategy = make_strategy("probe_two", probe_two, False)
    resampled = ResampledCandles(
        timeframe=1,
        count=1,
        open=np.array([100], dtype=np.int64),
        high=np.array([101], dtype=np.int64),
        low=np.array([99], dtype=np.int64),
        close=np.array([90], dtype=np.int64),
        volume=np.array([1], dtype=np.int64),
        last=np.array([2**31], dtype=np.int64),
    )
    cache = SignalCache.from_megabytes(1)
    with pytest.raises(ContractError) as info:
        cache.signals(strategy, {"level": 2}, resampled, instrument)
    assert (info.value.reason, info.value.field) == ("out_of_range", "signal")


def test_cache_reuses_and_zero_cache_works():
    candles = make_candles()
    bars = bars_from(candles)
    instrument = make_instrument()
    strategy = make_strategy("probe_two", probe_two, False)
    resampled = resampled_from(candles, 1)
    expected = compute_signals(strategy, {"level": 1}, bars, 1, instrument)
    cache = SignalCache.from_megabytes(1)
    first = cache.signals(strategy, {"level": 1}, resampled, instrument)
    second = cache.signals(strategy, {"level": 1}, resampled, instrument)
    assert first is second
    assert len(cache) == 1
    check_equal(first, expected, False)
    zero = SignalCache(0)
    zero_first = zero.signals(strategy, {"level": 1}, resampled, instrument)
    zero_second = zero.signals(strategy, {"level": 1}, resampled, instrument)
    assert len(zero) == 0
    assert zero.size_bytes == 0
    check_equal(zero_first, expected, False)
    check_equal(zero_second, expected, False)


def test_clear_removes_entries_and_size():
    cache = SignalCache(1024)
    value = SignalSet(
        entry_long=np.arange(4, dtype=np.int64),
        entry_short=np.empty(0, dtype=np.int64),
    )
    cache.put("first", value)
    assert len(cache) == 1
    assert cache.size_bytes > 0
    cache.clear()
    assert len(cache) == 0
    assert cache.size_bytes == 0
    assert cache.get("first") is None


def test_cache_limit_evicts_least_recently_used():
    def value(size):
        return SignalSet(
            entry_long=np.arange(size, dtype=np.int64),
            entry_short=np.empty(0, dtype=np.int64),
        )

    first = value(10)
    second = value(10)
    third = value(10)
    big = value(100)
    unit = signal_bytes(first)
    assert signal_bytes(second) == unit
    assert signal_bytes(third) == unit
    cache = SignalCache(2 * unit)
    cache.put("first", first)
    cache.put("second", second)
    assert cache.size_bytes == 2 * unit
    assert cache.get("first") is first
    cache.put("third", third)
    assert cache.get("second") is None
    assert cache.get("first") is first
    assert cache.get("third") is third
    assert cache.size_bytes == 2 * unit
    cache.put("big", big)
    assert cache.get("big") is None
    assert len(cache) == 2
    assert cache.size_bytes == 2 * unit
    zero = SignalCache(0)
    zero.put("first", first)
    assert len(zero) == 0
    with pytest.raises(ValueError):
        SignalCache(-1)


def test_concurrent_same_signal_and_multiple_keys():
    candles = make_candles()
    bars = bars_from(candles)
    instrument = make_instrument()
    strategy = make_strategy("probe_two", probe_two, False)
    expected = {
        (timeframe, level): compute_signals(
            strategy, {"level": level}, bars, timeframe, instrument
        )
        for timeframe in (1, 5)
        for level in (1, 2)
    }
    cache = SignalCache.from_megabytes(1)
    same_mode = resampled_from(candles, 5)
    barrier = threading.Barrier(8)

    def ask_same(_):
        barrier.wait()
        return cache.signals(strategy, {"level": 1}, same_mode, instrument)

    with ThreadPoolExecutor(max_workers=8) as pool:
        same_results = list(pool.map(ask_same, range(8)))
    for result in same_results:
        check_equal(result, expected[(5, 1)], False)
    assert len(cache) == 1

    modes = {timeframe: resampled_from(candles, timeframe) for timeframe in (1, 5)}
    jobs = [
        (timeframe, level) for _ in range(4) for timeframe in (1, 5) for level in (1, 2)
    ]

    def ask_job(job):
        timeframe, level = job
        result = cache.signals(strategy, {"level": level}, modes[timeframe], instrument)
        return job, result

    with ThreadPoolExecutor(max_workers=8) as pool:
        mixed = list(pool.map(ask_job, jobs))
    for (timeframe, level), result in mixed:
        check_equal(result, expected[(timeframe, level)], False)
    assert cache.size_bytes <= cache.limit_bytes


def test_different_candles_do_not_share_cache_entries():
    instrument = make_instrument()
    strategy = make_strategy("probe_two", probe_two, False)
    candles = make_candles()
    changed = Candles(
        ts=candles.ts,
        open=candles.open + 1,
        high=candles.high + 1,
        low=candles.low + 1,
        close=candles.close + 1,
        volume=candles.volume,
    )
    first = resampled_from(candles, 5)
    second = resampled_from(changed, 5)
    assert first.identity != second.identity
    cache = SignalCache.from_megabytes(1)
    cache.signals(strategy, {"level": 1}, first, instrument)
    result = cache.signals(strategy, {"level": 1}, second, instrument)
    assert len(cache) == 2
    expected = compute_signals(
        strategy, {"level": 1}, bars_from(changed), 5, instrument
    )
    check_equal(result, expected, False)


def test_equal_candles_prepared_twice_share_cache_entries():
    cache = SignalCache.from_megabytes(1)
    strategy = probe_strategy()
    first = prepare_round(
        probe_candles(),
        strategy,
        probe_round(),
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=600,
        forced_close_time=600,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=cache,
    )
    second = prepare_round(
        probe_candles(),
        strategy,
        probe_round(),
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=600,
        forced_close_time=600,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=cache,
    )
    assert first.resampled.identity == second.resampled.identity
    first_signal = cache.signals(
        first.strategy, {"level": 100}, first.resampled, first.instrument
    )
    second_signal = cache.signals(
        second.strategy, {"level": 100}, second.resampled, second.instrument
    )
    assert first_signal is second_signal
    assert len(cache) == 1


def test_candle_identity_is_computed_once_per_prepared_round(monkeypatch):
    from strategy_lab.mining.evaluation import signal_cache as signal_cache_module

    calls = []
    original = signal_cache_module._candle_identity

    def spy(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(signal_cache_module, "_candle_identity", spy)
    cache = SignalCache.from_megabytes(1)
    prepared = prepare_round(
        probe_candles(),
        probe_strategy(),
        probe_round(),
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=600,
        forced_close_time=600,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=cache,
    )
    assert len(calls) == 1
    for level in (100, 102, 100, 102):
        cache.signals(
            prepared.strategy, {"level": level}, prepared.resampled, prepared.instrument
        )
    assert len(calls) == 1


def test_clear_during_signal_computation_does_not_store_stale_entry():
    started = threading.Event()
    release = threading.Event()

    def blocking_signal(open_, high, low, close, volume, tick, point, level):
        started.set()
        assert release.wait(timeout=5)
        size = close.shape[0]
        return np.zeros(size, dtype=np.bool_), np.zeros(size, dtype=np.bool_)

    instrument = make_instrument()
    strategy = make_strategy("blocking", blocking_signal, False)
    resampled = resampled_from(make_candles(), 1)
    cache = SignalCache.from_megabytes(1)
    results = []
    errors = []

    def worker():
        try:
            results.append(cache.signals(strategy, {"level": 1}, resampled, instrument))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    assert started.wait(timeout=5)
    cache.clear()
    release.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert errors == []
    assert len(results) == 1
    assert len(cache) == 0
    assert cache.size_bytes == 0
    cache.signals(strategy, {"level": 1}, resampled, instrument)
    assert len(cache) == 1
