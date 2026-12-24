import numpy as np
import pytest

from trading_core.contracts.errors import ContractError
from trading_core.engine.regions import (
    RegionMarket,
    evaluate_regions,
    prepare_grid,
)
from trading_core.engine.regions_grid import prepare_bars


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


def test_unsorted_bars_and_invalid_grids_raise():
    ts = np.array(
        [
            np.datetime64("2026-03-02T10:00", "us"),
            np.datetime64("2026-03-02T09:00", "us"),
        ],
        dtype="datetime64[us]",
    )
    close = np.array([100, 100], dtype=np.int64)
    with pytest.raises(ContractError):
        prepare_grid(
            ts,
            close,
            start=0,
            last_entry_time=20,
            forced_close_time=30,
            step=10,
            trading_days=(1,),
            min_weekdays=1,
        )
    good = make_ts(["2026-03-02"] * 2, [0, 10])
    for kwargs in [
        dict(start=0, last_entry_time=5, forced_close_time=30, step=10),
        dict(start=0, last_entry_time=20, forced_close_time=30, step=0),
        dict(
            start=0, last_entry_time=20, forced_close_time=30, step=10, min_weekdays=2
        ),
        dict(
            start=0,
            last_entry_time=20,
            forced_close_time=30,
            step=10,
            trading_days=(1, 1),
        ),
        dict(
            start=0,
            last_entry_time=20,
            forced_close_time=30,
            step=10,
            trading_days=(8,),
        ),
        dict(start=0, last_entry_time=20, forced_close_time=15, step=10),
        dict(start=0, last_entry_time=25, forced_close_time=30, step=10),
        dict(start=-1, last_entry_time=20, forced_close_time=30, step=10),
        dict(start=0, last_entry_time=20, forced_close_time=1440, step=10),
    ]:
        values = {"trading_days": (1,), "min_weekdays": 1}
        values.update(kwargs)
        with pytest.raises(ContractError):
            prepare_grid(good, close, **values)
    with pytest.raises(ContractError):
        prepare_grid(
            good,
            np.array([100], dtype=np.int64),
            start=0,
            last_entry_time=20,
            forced_close_time=30,
            step=10,
            trading_days=(1,),
            min_weekdays=1,
        )


def test_invalid_trade_arrays_and_market_raise():
    ts = make_ts(["2026-03-02"] * 2, [0, 10])
    grid = prepare_grid(
        ts,
        np.array([100, 110], dtype=np.int64),
        start=0,
        last_entry_time=10,
        forced_close_time=20,
        step=10,
        trading_days=(1,),
        min_weekdays=1,
    )
    market = make_market()
    with pytest.raises(ContractError):
        evaluate_regions(
            grid,
            market,
            np.array([0, -1]),
            np.array([1, 1]),
            np.array([1, 1]),
            np.array([100, 100]),
            np.array([100, 100]),
        )
    with pytest.raises(ContractError):
        evaluate_regions(
            grid,
            market,
            np.array([1, 0]),
            np.array([1, 1]),
            np.array([1, 1]),
            np.array([100, 100]),
            np.array([100, 100]),
        )
    with pytest.raises(ContractError):
        evaluate_regions(
            grid,
            market,
            np.array([0]),
            np.array([1]),
            np.array([2]),
            np.array([100]),
            np.array([100]),
        )
    with pytest.raises(ContractError):
        evaluate_regions(
            grid,
            market,
            np.array([0]),
            np.array([1]),
            np.array([1]),
            np.array([100.0]),
            np.array([100]),
        )
    with pytest.raises(ContractError):
        RegionMarket(
            price_scale=0,
            tick=1,
            point_value=1.0,
            brokerage=0.0,
            fees=0.0,
            slippage=0,
            contracts=1,
        )


def test_prepare_grid_bars_must_match_ts_and_close():
    ts = make_ts(["2026-03-02"] * 2, [0, 10])
    close = np.array([100, 110], dtype=np.int64)
    bars = prepare_bars(ts, close)
    values = dict(
        start=0,
        last_entry_time=10,
        forced_close_time=20,
        step=10,
        trading_days=(1,),
        min_weekdays=1,
    )
    grid = prepare_grid(ts, close, bars=bars, **values)
    assert grid.close.tolist() == [100, 110]
    with pytest.raises(ContractError):
        prepare_grid(ts, close + 1, bars=bars, **values)
    other_ts = make_ts(["2026-03-02"] * 2, [0, 11])
    with pytest.raises(ContractError):
        prepare_grid(other_ts, close, bars=bars, **values)
