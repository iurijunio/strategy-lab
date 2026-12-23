import gc
import weakref
from dataclasses import replace

import numpy as np

from strategy_lab.mining.evaluation import prepared as prepared_module
from strategy_lab.mining.evaluation.prepared import SHARED_GRID_FIELDS, prepare_round
from strategy_lab.mining.planning.rounds import Gene
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from trading_core.candles.model import Candles

from round_support import (
    probe_candles,
    probe_instrument,
    probe_round,
    probe_strategy,
)


def three_start_round():
    base = probe_round()
    genes = tuple(
        Gene("window_start", ("09:00", "09:30", "10:00"))
        if gene.name == "window_start"
        else gene
        for gene in base.genes
    )
    total = 1
    for gene in genes:
        total *= len(gene.values)
    return replace(base, genes=genes, combinations=total)


def test_prepare_round_shares_each_grid_right_after_building(monkeypatch):
    original = prepared_module.prepare_grid
    refs = []
    alive = []

    def spy(*args, **kwargs):
        gc.collect()
        alive.append(sum(1 for ref in refs if ref() is not None))
        grid = original(*args, **kwargs)
        refs.append(weakref.ref(grid.day_of_bar))
        return grid

    monkeypatch.setattr(prepared_module, "prepare_grid", spy)
    prepared = prepare_round(
        probe_candles(),
        probe_strategy(),
        three_start_round(),
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=630,
        forced_close_time=630,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=SignalCache(0),
    )
    assert len(refs) == 3
    assert alive == [0, 1, 2]
    grids = list(prepared.grids.values())
    assert len(grids) == 3
    for name in SHARED_GRID_FIELDS:
        left = getattr(grids[0], name)
        right = getattr(grids[1], name)
        third = getattr(grids[2], name)
        if isinstance(left, np.ndarray):
            assert np.shares_memory(left, right), name
            assert np.shares_memory(left, third), name
        else:
            assert left is right, name
            assert left is third, name
    for name in ("close_bars", "pair_end", "pair_close", "ends"):
        assert not np.shares_memory(getattr(grids[0], name), getattr(grids[1], name)), (
            name
        )


def test_prepare_round_prepares_bars_once(monkeypatch):
    calls = []
    original = getattr(prepared_module, "prepare_bars", None)

    def spy(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(prepared_module, "prepare_bars", spy, raising=False)
    prepare_round(
        probe_candles(),
        probe_strategy(),
        three_start_round(),
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=630,
        forced_close_time=630,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=SignalCache(0),
    )
    assert len(calls) == 1


def prepare_cached(candles, cache, strategy):
    return prepare_round(
        candles,
        strategy,
        probe_round(),
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=630,
        forced_close_time=630,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=cache,
    )


def test_equal_candles_prepared_twice_share_and_different_candles_do_not():
    cache = SignalCache.from_megabytes(1)
    strategy = probe_strategy()
    first = prepare_cached(probe_candles(), cache, strategy)
    second = prepare_cached(probe_candles(), cache, strategy)
    first_signal = cache.signals(
        first.strategy, {"level": 100}, first.resampled, first.instrument
    )
    second_signal = cache.signals(
        second.strategy, {"level": 100}, second.resampled, second.instrument
    )
    assert first.resampled.identity == second.resampled.identity
    assert first_signal is second_signal
    assert len(cache) == 1
    base = probe_candles()
    changed = Candles(
        ts=base.ts,
        open=base.open,
        high=base.high,
        low=base.low,
        close=base.close,
        volume=base.volume + 1,
    )
    third = prepare_cached(changed, cache, strategy)
    third_signal = cache.signals(
        third.strategy, {"level": 100}, third.resampled, third.instrument
    )
    assert third.resampled.identity != first.resampled.identity
    assert third_signal is not first_signal
    assert len(cache) == 2
