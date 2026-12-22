import numpy as np
import pytest

from trading_core.engine.regions import (
    RegionMarket,
    evaluate_regions,
    prepare_grid,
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


def region_at(results, end, close, weekdays):
    pairs = np.flatnonzero((results.pair_end == end) & (results.pair_close == close))
    assert pairs.size == 1
    return int(pairs[0]), results.groups.index(tuple(weekdays))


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


@pytest.mark.parametrize(
    "side,expected_net,expected_dd,expected_fr",
    [
        (1, 33.0, 2.0, 16.5),
        (-1, -47.0, 47.0, -1.0),
    ],
)
def test_cut_on_close_bar_uses_close_price_and_slippage(
    side, expected_net, expected_dd, expected_fr
):
    ts = make_ts(["2026-03-02"] * 4, [0, 10, 20, 30])
    grid = trade_grid(ts, [100, 110, 120, 130])
    market = make_market(point_value=2.0, brokerage=1.0, fees=0.5, slippage=2)
    results = evaluate_regions(
        grid,
        market,
        np.array([1]),
        np.array([3]),
        np.array([side]),
        np.array([100]),
        np.array([200]),
    )
    for end in (10, 20):
        pair, group = region_at(results, end, 20, (1,))
        assert results.trades[pair, group] == 1
        assert results.computed[pair, group]
        assert results.net[pair, group] == expected_net
        assert results.drawdown[pair, group] == expected_dd
        assert results.fr[pair, group] == expected_fr


def test_exit_before_close_bar_and_on_close_bar_stay_unchanged():
    ts = make_ts(["2026-03-02"] * 4, [0, 10, 20, 30])
    grid = trade_grid(ts, [100, 110, 120, 130])
    market = make_market(slippage=2)
    results = evaluate_regions(
        grid,
        market,
        np.array([0, 1]),
        np.array([1, 2]),
        np.array([1, 1]),
        np.array([100, 100]),
        np.array([111, 115]),
    )
    pair, group = region_at(results, 20, 20, (1,))
    assert results.trades[pair, group] == 2
    assert results.net[pair, group] == 11.0 + 15.0


def test_missing_bar_at_close_time_uses_first_bar_after_close_minute():
    ts = make_ts(["2026-03-02"] * 5, [0, 10, 20, 40, 50])
    grid = trade_grid(ts, [100, 110, 120, 130, 140])
    market = make_market(slippage=2)
    results = evaluate_regions(
        grid,
        market,
        np.array([1]),
        np.array([4]),
        np.array([1]),
        np.array([100]),
        np.array([200]),
    )
    pair, group = region_at(results, 20, 30, (1,))
    assert results.net[pair, group] == 28.0


def test_zero_drawdown_counts_one_tick_in_money():
    ts = make_ts(["2026-03-02"] * 3, [0, 10, 20])
    grid = trade_grid(ts, [100, 110, 120], trading_days=(1,), min_weekdays=1)
    market = make_market(tick=3, point_value=4.0, contracts=2)
    results = evaluate_regions(
        grid,
        market,
        np.array([0, 1]),
        np.array([1, 2]),
        np.array([1, 1]),
        np.array([100, 100]),
        np.array([110, 105]),
    )
    pair, group = region_at(results, 10, 20, (1,))
    assert results.trades[pair, group] == 2
    assert results.net[pair, group] == 120.0
    assert results.drawdown[pair, group] == 24.0
    assert results.fr[pair, group] == 5.0


def test_drawdown_peak_starts_at_zero():
    ts = make_ts(["2026-03-02"] * 3, [0, 10, 20])
    grid = trade_grid(ts, [100, 110, 120], trading_days=(1,), min_weekdays=1)
    market = make_market()
    results = evaluate_regions(
        grid,
        market,
        np.array([0, 1]),
        np.array([1, 2]),
        np.array([1, 1]),
        np.array([100, 100]),
        np.array([90, 105]),
    )
    pair, group = region_at(results, 10, 20, (1,))
    assert results.net[pair, group] == -5.0
    assert results.drawdown[pair, group] == 10.0
    assert results.fr[pair, group] == -0.5


def test_weekday_sums_and_groups():
    days = ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06"]
    ts = make_ts(days, [0, 0, 0, 0, 0])
    grid = trade_grid(
        ts,
        [100, 100, 100, 100, 100],
        start=0,
        last_entry_time=2,
        forced_close_time=3,
        step=1,
        trading_days=(1, 2, 3, 4, 5),
        min_weekdays=2,
    )
    market = make_market()
    results = evaluate_regions(
        grid,
        market,
        np.array([0, 1, 2, 3, 4]),
        np.array([0, 1, 2, 3, 4]),
        np.ones(5, dtype=np.int64),
        np.full(5, 100),
        np.array([110, 120, 130, 140, 150]),
    )
    pair = int(np.flatnonzero((results.pair_end == 1) & (results.pair_close == 1))[0])
    assert results.weekday_trades[pair].tolist() == [1, 1, 1, 1, 1]
    assert results.weekday_net[pair].tolist() == [10.0, 20.0, 30.0, 40.0, 50.0]
    for weekdays, trades, net, dd, fr in [
        ((1, 3), 2, 40.0, 1.0, 40.0),
        ((2, 4), 2, 60.0, 1.0, 60.0),
        ((1, 2, 3, 4, 5), 5, 150.0, 1.0, 150.0),
    ]:
        group = results.groups.index(weekdays)
        assert results.trades[pair, group] == trades
        assert results.net[pair, group] == net
        assert results.drawdown[pair, group] == dd
        assert results.fr[pair, group] == fr


def test_second_instrument_price_scale_and_clock_offset(CENTS):
    ts = make_ts(["2026-03-02"] * 5, [600, 610, 620, 630, 640])
    closes = [10000, 10100, 10200, 10300, 10400]
    grid = trade_grid(
        ts,
        closes,
        start=600,
        last_entry_time=630,
        forced_close_time=640,
        step=10,
        trading_days=(1,),
        min_weekdays=1,
    )
    market = RegionMarket(
        price_scale=CENTS.price_scale,
        tick=CENTS.tick_in_stored_units,
        point_value=float(CENTS.point_value),
        brokerage=float(CENTS.brokerage),
        fees=float(CENTS.fees),
        slippage=CENTS.tick_in_stored_units,
        contracts=1,
    )
    assert CENTS.clock_offset_minutes == 360
    results = evaluate_regions(
        grid,
        market,
        np.array([1]),
        np.array([3]),
        np.array([1]),
        np.array([10000]),
        np.array([11000]),
    )
    pair, group = region_at(results, 620, 620, (1,))
    assert results.net[pair, group] == 7.25
    assert results.drawdown[pair, group] == 1.25
    assert results.fr[pair, group] == 7.25 / 1.25
