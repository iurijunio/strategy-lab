from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from numba.core.caching import NullCache

from trading_core.contracts.errors import ContractError
from trading_core.engine import regions_kernel
from trading_core.engine.regions import (
    RegionMarket,
    evaluate_regions,
    prepare_grid,
    region_trade_nets,
)


def make_ts(days, minutes):
    return np.array(
        [
            np.datetime64(day, "us") + np.timedelta64(minute, "m")
            for day, minute in zip(days, minutes)
        ],
        dtype="datetime64[us]",
    )


def make_market(**overrides):
    values = {
        "price_scale": 1,
        "tick": 1,
        "point_value": 1.0,
        "brokerage": 0.0,
        "fees": 0.0,
        "slippage": 0,
        "contracts": 1,
    }
    values.update(overrides)
    return RegionMarket(**values)


def trade_grid(ts, closes, **overrides):
    values = {
        "start": 0,
        "last_entry_time": 20,
        "forced_close_time": 30,
        "step": 10,
        "trading_days": (1,),
        "min_weekdays": 1,
    }
    values.update(overrides)
    return prepare_grid(ts, np.asarray(closes, dtype=np.int64), **values)


def test_evaluate_regions_returns_grid_pair_arrays_read_only():
    ts = make_ts(["2026-03-02"] * 2, [0, 10])
    grid = trade_grid(ts, [100, 110])
    market = make_market()
    results = evaluate_regions(
        grid,
        market,
        np.array([0]),
        np.array([1]),
        np.array([1]),
        np.array([100]),
        np.array([110]),
    )
    for name in ("pair_end", "pair_close"):
        result = getattr(results, name)
        assert result is getattr(grid, name)
        assert not result.flags.writeable
        with pytest.raises(ValueError):
            result[0] = 0


def test_region_below_minimum_is_marked():
    ts = make_ts(["2026-03-02", "2026-03-03"], [0, 0])
    grid = trade_grid(
        ts,
        [100, 100],
        start=0,
        last_entry_time=2,
        forced_close_time=3,
        step=1,
        trading_days=(1, 2),
        min_weekdays=1,
    )
    market = make_market()
    arrays = (
        np.array([0]),
        np.array([0]),
        np.array([1]),
        np.array([100]),
        np.array([110]),
    )
    skipped = evaluate_regions(grid, market, *arrays, min_trades=2)
    pair = int(np.flatnonzero((skipped.pair_end == 1) & (skipped.pair_close == 1))[0])
    for weekdays, count, net in [((1,), 1, 10.0), ((2,), 0, 0.0), ((1, 2), 1, 10.0)]:
        group = skipped.groups.index(weekdays)
        assert skipped.trades[pair, group] == count
        assert skipped.net[pair, group] == net
        assert not skipped.computed[pair, group]
        assert np.isnan(skipped.drawdown[pair, group])
        assert np.isnan(skipped.fr[pair, group])
    active = evaluate_regions(grid, market, *arrays, min_trades=1)
    group = active.groups.index((1,))
    assert active.computed[pair, group]
    assert active.drawdown[pair, group] == 1.0
    assert active.fr[pair, group] == 10.0
    group = active.groups.index((2,))
    assert not active.computed[pair, group]
    assert np.isnan(active.drawdown[pair, group])


def test_selected_region_nets_and_exit_day():
    ts = make_ts(
        ["2026-03-02"] * 4 + ["2026-03-03"] * 4,
        [0, 10, 20, 30, 0, 10, 20, 30],
    )
    closes = [100, 110, 120, 130, 200, 210, 220, 230]
    grid = trade_grid(
        ts,
        closes,
        start=0,
        last_entry_time=20,
        forced_close_time=30,
        step=10,
        trading_days=(1, 2),
        min_weekdays=1,
    )
    market = make_market()
    entry_i = np.array([1, 5])
    exit_i = np.array([3, 7])
    side = np.array([1, 1])
    entry_px = np.array([100, 190])
    exit_px = np.array([200, 300])
    net, day = region_trade_nets(
        grid,
        market,
        entry_i,
        exit_i,
        side,
        entry_px,
        exit_px,
        end=20,
        close=20,
        weekdays=(1, 2),
    )
    monday = int(np.datetime64("2026-03-02", "D").astype(np.int64))
    tuesday = int(np.datetime64("2026-03-03", "D").astype(np.int64))
    assert net.tolist() == [20.0, 30.0]
    assert day.tolist() == [monday, tuesday]
    net, day = region_trade_nets(
        grid,
        market,
        entry_i,
        exit_i,
        side,
        entry_px,
        exit_px,
        end=20,
        close=20,
        weekdays=(2,),
    )
    assert net.tolist() == [30.0]
    assert day.tolist() == [tuesday]
    with pytest.raises(ContractError):
        region_trade_nets(
            grid,
            market,
            entry_i,
            exit_i,
            side,
            entry_px,
            exit_px,
            end=15,
            close=20,
            weekdays=(1,),
        )
    with pytest.raises(ContractError):
        region_trade_nets(
            grid,
            market,
            entry_i,
            exit_i,
            side,
            entry_px,
            exit_px,
            end=20,
            close=20,
            weekdays=(6,),
        )


def test_kernel_options_and_thread_safety():
    ts = make_ts(["2026-03-02"] * 3, [0, 10, 20])
    grid = trade_grid(ts, [100, 110, 120], trading_days=(1,), min_weekdays=1)
    market = make_market()
    args = (
        np.array([0, 1]),
        np.array([1, 2]),
        np.array([1, 1]),
        np.array([100, 100]),
        np.array([90, 105]),
    )
    first = evaluate_regions(grid, market, *args)
    options = regions_kernel.evaluate.targetoptions
    assert options.get("nopython") is True
    assert options.get("nogil") is True
    assert not options.get("parallel")
    assert not options.get("fastmath")
    assert isinstance(regions_kernel.evaluate._cache, NullCache)
    assert len(regions_kernel.evaluate.nopython_signatures) >= 1

    def run(_):
        result = evaluate_regions(grid, market, *args)
        return (
            result.trades.tolist(),
            result.net.tolist(),
            result.drawdown.tolist(),
            result.fr.tolist(),
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        outputs = list(pool.map(run, range(8)))
    expected = (
        first.trades.tolist(),
        first.net.tolist(),
        first.drawdown.tolist(),
        first.fr.tolist(),
    )
    assert all(output == expected for output in outputs)
