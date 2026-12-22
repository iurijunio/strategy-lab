import numpy as np
from numba.core.caching import NullCache

from trading_core.engine import kernel


def make_bars(rows):
    matrix = np.array(rows, dtype=np.int64)
    return {
        "open": matrix[:, 0].copy(),
        "high": matrix[:, 1].copy(),
        "low": matrix[:, 2].copy(),
        "close": matrix[:, 3].copy(),
    }


def call(
    bars,
    *,
    entry_long=None,
    entry_short=None,
    exit_long=None,
    exit_short=None,
    window=None,
    close_time=None,
    day_id=None,
    stop=None,
    target=None,
    allow_long=True,
    allow_short=True,
    reverse=False,
    slippage=0,
    capacity=16,
):
    count = bars["open"].shape[0]
    false = np.zeros(count, dtype=np.bool_)
    true = np.ones(count, dtype=np.bool_)
    zeros = np.zeros(count, dtype=np.int64)
    ones = np.ones(count, dtype=np.int64)
    args = {
        "entry_long": false
        if entry_long is None
        else np.asarray(entry_long, dtype=np.bool_),
        "entry_short": false
        if entry_short is None
        else np.asarray(entry_short, dtype=np.bool_),
        "exit_long": false
        if exit_long is None
        else np.asarray(exit_long, dtype=np.bool_),
        "exit_short": false
        if exit_short is None
        else np.asarray(exit_short, dtype=np.bool_),
        "window": true if window is None else np.asarray(window, dtype=np.bool_),
        "close_time": false
        if close_time is None
        else np.asarray(close_time, dtype=np.bool_),
        "day_id": ones if day_id is None else np.asarray(day_id, dtype=np.int64),
        "stop": zeros if stop is None else np.asarray(stop, dtype=np.int64),
        "target": zeros if target is None else np.asarray(target, dtype=np.int64),
    }
    names = (
        "entry_i",
        "exit_i",
        "side",
        "entry_px",
        "exit_px",
        "reason",
        "mae",
        "mfe",
        "stop_px",
        "target_px",
        "ambiguous",
    )
    out = {name: np.empty(capacity, dtype=np.int64) for name in names}
    n_trades, ambiguous, overflow = kernel.run(
        bars["open"],
        bars["high"],
        bars["low"],
        bars["close"],
        args["entry_long"],
        args["entry_short"],
        args["exit_long"],
        args["exit_short"],
        args["window"],
        args["close_time"],
        args["day_id"],
        args["stop"],
        args["target"],
        allow_long,
        allow_short,
        reverse,
        slippage,
        capacity,
        out["entry_i"],
        out["exit_i"],
        out["side"],
        out["entry_px"],
        out["exit_px"],
        out["reason"],
        out["mae"],
        out["mfe"],
        out["stop_px"],
        out["target_px"],
        out["ambiguous"],
    )
    return (
        n_trades,
        ambiguous,
        overflow,
        {name: out[name][:n_trades].copy() for name in names},
    )


def test_kernel_compiles_nopython_and_nogil():
    bars = make_bars([(100, 101, 99, 100), (110, 111, 109, 110)])
    count, ambiguous, overflow, trades = call(
        bars, entry_long=[True, False], close_time=[False, True], slippage=1
    )
    assert count == 1
    assert ambiguous == 0
    assert overflow is False
    assert trades["entry_px"].tolist() == [111]
    assert len(kernel.run.nopython_signatures) >= 1
    options = kernel.run.targetoptions
    assert options.get("nopython") is True
    assert options.get("nogil") is True
    assert not options.get("parallel")
    assert not options.get("fastmath")
    assert isinstance(kernel.run._cache, NullCache)


def test_entry_and_forced_close_same_bar_hand_values():
    bars = make_bars([(100, 101, 99, 100), (110, 112, 108, 111)])
    count, ambiguous, overflow, trades = call(
        bars,
        entry_long=[True, False],
        close_time=[False, True],
        slippage=1,
    )
    assert (count, ambiguous, overflow) == (1, 0, False)
    assert trades["entry_i"].tolist() == [1]
    assert trades["exit_i"].tolist() == [1]
    assert trades["side"].tolist() == [1]
    assert trades["entry_px"].tolist() == [111]
    assert trades["exit_px"].tolist() == [110]
    assert trades["reason"].tolist() == [3]
    assert trades["mae"].tolist() == [-3]
    assert trades["mfe"].tolist() == [1]
    assert trades["stop_px"].tolist() == [0]
    assert trades["target_px"].tolist() == [0]
    assert trades["ambiguous"].tolist() == [0]


def test_signal_exit_at_open_skips_exit_bar_in_mae_and_mfe():
    bars = make_bars(
        [
            (100, 101, 99, 100),
            (100, 102, 98, 101),
            (101, 104, 97, 102),
            (102, 200, 10, 102),
        ]
    )
    count, ambiguous, overflow, trades = call(
        bars,
        entry_long=[True, False, False, False],
        exit_long=[False, False, True, False],
        window=[True, True, True, True],
        slippage=0,
    )
    assert (count, ambiguous, overflow) == (1, 0, False)
    assert trades["entry_i"].tolist() == [1]
    assert trades["exit_i"].tolist() == [3]
    assert trades["entry_px"].tolist() == [100]
    assert trades["exit_px"].tolist() == [102]
    assert trades["reason"].tolist() == [2]
    assert trades["mae"].tolist() == [-3]
    assert trades["mfe"].tolist() == [4]


def test_stop_and_target_same_bar_stop_wins_and_ambiguous():
    bars = make_bars([(100, 101, 99, 100), (100, 111, 89, 100)])
    count, ambiguous, overflow, trades = call(
        bars,
        entry_long=[True, False],
        stop=[0, 10],
        target=[0, 10],
        slippage=0,
    )
    assert (count, ambiguous, overflow) == (1, 1, False)
    assert trades["entry_px"].tolist() == [100]
    assert trades["exit_px"].tolist() == [90]
    assert trades["reason"].tolist() == [0]
    assert trades["mae"].tolist() == [-11]
    assert trades["mfe"].tolist() == [11]
    assert trades["stop_px"].tolist() == [90]
    assert trades["target_px"].tolist() == [110]
    assert trades["ambiguous"].tolist() == [1]


def test_overflow_marks_only_when_a_trade_beyond_capacity_arrives():
    bars = make_bars(
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (100, 101, 99, 100),
        ]
    )
    kwargs = {
        "entry_long": [True, False, True, False],
        "close_time": [False, True, False, True],
        "day_id": [1, 1, 2, 2],
        "slippage": 0,
    }
    count, ambiguous, overflow, trades = call(bars, capacity=1, **kwargs)
    assert (count, ambiguous, overflow) == (1, 0, True)
    assert trades["entry_i"].tolist() == [1]
    assert trades["exit_i"].tolist() == [1]
    assert trades["reason"].tolist() == [3]
    count2, ambiguous2, overflow2, _ = call(bars, capacity=2, **kwargs)
    assert (count2, ambiguous2, overflow2) == (2, 0, False)
    count3, ambiguous3, overflow3, _ = call(bars, capacity=3, **kwargs)
    assert (count3, ambiguous3, overflow3) == (2, 0, False)
