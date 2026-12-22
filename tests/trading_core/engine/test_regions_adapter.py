import numpy as np
import pytest

from trading_core.contracts.errors import ContractError
from trading_core.contracts.trades import FIELDS, Trades
from trading_core.engine.regions import (
    evaluate_regions,
    evaluate_trades,
    market_from_rules,
    prepare_grid,
    region_trade_nets_from_trades,
    trade_arrays,
)
from trading_core.engine.rules import Rules
from trading_core.engine.run import Signals, execute


def test_adapter_overflow_and_invalid_inputs(SIMPLE, bars_at, make_rules, make_signals):
    bars = bars_at(
        [600, 601, 602, 603],
        [
            (100, 101, 99, 100),
            (101, 102, 100, 101),
            (100, 103, 99, 102),
            (100, 101, 99, 100),
        ],
    )
    signals = make_signals(4, entry_long=[0])
    rules = make_rules(
        direction="long",
        weekdays=(1,),
        entry_start=600,
        entry_end=602,
        forced_close=603,
        exit_mode="no_signal_exit",
        capacity=10,
    )
    trades = execute(signals, bars, rules, SIMPLE)
    grid = prepare_grid(
        bars["ts"],
        bars["close"],
        start=600,
        last_entry_time=602,
        forced_close_time=603,
        step=1,
        trading_days=(1,),
        min_weekdays=1,
    )
    market = market_from_rules(SIMPLE, rules)
    columns = {name: getattr(trades, name) for name in FIELDS}
    overflow = Trades(**columns, overflow=True)
    with pytest.raises(ContractError):
        evaluate_trades(grid, market, overflow)
    arrays = trade_arrays(grid, trades, market)
    with pytest.raises(ContractError):
        evaluate_regions(grid, market, arrays[0][:-1], *arrays[1:])
    with pytest.raises(ContractError):
        evaluate_regions(
            grid,
            market,
            np.array([1, 0]),
            np.array([1, 2]),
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
            arrays[0],
            arrays[1],
            arrays[2],
            arrays[3],
            arrays[4],
            min_trades=-1,
        )
    net, day = region_trade_nets_from_trades(
        grid, market, trades, end=602, close=603, weekdays=(1,)
    )
    direct = execute(
        signals,
        bars,
        Rules(
            direction="long",
            weekdays=(1,),
            entry_start=600,
            entry_end=602,
            forced_close=603,
            contracts=1,
            exit_mode="no_signal_exit",
            slippage_ticks=1,
            capacity=10,
        ),
        SIMPLE,
    )
    assert net.tolist() == direct.net.tolist()
    assert (
        day.tolist() == direct.exit_ts.astype("datetime64[D]").astype(np.int64).tolist()
    )
