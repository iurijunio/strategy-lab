import numpy as np
import pytest

from trading_core.engine.function_check import check_signal
from trading_core.strategies import channel_breakout

TICK = 5
POINT = 1


def run_signal(
    high,
    low,
    close,
    *,
    tick=TICK,
    point=POINT,
    channel_period=3,
    offset_ticks=0,
    min_width_points=0,
):
    high = np.ascontiguousarray(high, dtype=np.int64)
    low = np.ascontiguousarray(low, dtype=np.int64)
    close = np.ascontiguousarray(close, dtype=np.int64)
    open_ = close.copy()
    volume = np.zeros(close.shape[0], dtype=np.int64)
    long_, short = channel_breakout.signal(
        open_,
        high,
        low,
        close,
        volume,
        tick,
        point,
        channel_period,
        offset_ticks,
        min_width_points,
    )
    return long_, short


def naive_signal(
    open_,
    high,
    low,
    close,
    volume,
    tick,
    point,
    channel_period,
    offset_ticks,
    min_width_points,
):
    size = close.shape[0]
    long_ = np.zeros(size, dtype=np.bool_)
    short = np.zeros(size, dtype=np.bool_)
    minimum = min_width_points * point
    offset = offset_ticks * tick
    previous_long = False
    previous_short = False
    for index in range(size):
        if index < channel_period:
            previous_long = False
            previous_short = False
            continue
        top = int(high[index - channel_period : index].max())
        bottom = int(low[index - channel_period : index].min())
        valid = (top - bottom) >= minimum
        cond_long = bool(valid and close[index] > top + offset)
        cond_short = bool(valid and close[index] < bottom - offset)
        long_[index] = cond_long and not previous_long
        short[index] = cond_short and not previous_short
        previous_long = cond_long
        previous_short = cond_short
    return long_, short


def random_bars(seed, size):
    rng = np.random.default_rng(seed)
    base = 10000 + np.cumsum(rng.integers(-60, 61, size=size, dtype=np.int64))
    high = base + rng.integers(0, 150, size=size, dtype=np.int64)
    low = base - rng.integers(0, 150, size=size, dtype=np.int64)
    close = rng.integers(low, high + 1, dtype=np.int64)
    open_ = rng.integers(low, high + 1, dtype=np.int64)
    volume = rng.integers(0, 1000, size=size, dtype=np.int64)
    return open_, high, low, close, volume


def test_declaration_and_ranges():
    strategy = channel_breakout.strategy
    assert strategy.name == "channel_breakout"
    assert strategy.label == "Rompimento de canal"
    assert strategy.own_exit is False
    assert [param.name for param in strategy.params] == [
        "channel_period",
        "offset_ticks",
        "min_width_points",
    ]
    expected = [
        (1, None, 20, 1),
        (0, None, 1, 1),
        (0, None, 0, 50),
    ]
    for param, (low, high, default, step) in zip(strategy.params, expected):
        assert param.kind == "signal"
        assert param.type == "int"
        assert (param.min, param.max, param.default, param.step) == (
            low,
            high,
            default,
            step,
        )
        assert param.step_mode == "fixed"
        assert param.label.strip()
    assert strategy.warmup({"channel_period": 20}) == 20
    assert strategy.warmup({"channel_period": 1}) == 1
    assert strategy.warmup({"channel_period": 1000000}) == 1000000


def test_check_signal_accepts_strategy():
    assert check_signal(channel_breakout.strategy) is None


def test_build_strategy_is_cached():
    first = channel_breakout.build_strategy()
    second = channel_breakout.build_strategy()
    assert first is second
    assert first.signal is second.signal


def test_long_and_short_entries():
    high = [10, 12, 11, 13, 11, 11, 11, 14]
    low = [8, 9, 8, 10, 7, 8, 9, 11]
    close = [9, 10, 9, 13, 6, 12, 11, 13]
    long_, short = run_signal(high, low, close)
    assert long_.dtype == np.bool_
    assert short.dtype == np.bool_
    assert long_.tolist() == [False, False, False, True, False, False, False, True]
    assert short.tolist() == [False, False, False, False, True, False, False, False]


def test_exact_touch_gives_no_signal():
    high = [10, 12, 11, 12, 12, 12, 15]
    low = [8, 9, 8, 8, 7, 8, 7]
    close = [9, 10, 9, 12, 8, 10, 15]
    long_, short = run_signal(high, low, close)
    assert long_.tolist() == [False, False, False, False, False, False, True]
    assert short.tolist() == [False] * 7


@pytest.mark.parametrize(
    "close_value,expected_long,expected_short",
    [
        (122, False, False),
        (123, True, False),
        (98, False, False),
        (97, False, True),
    ],
)
def test_offset_ticks_strict(close_value, expected_long, expected_short):
    high = [110, 112, 111, 130]
    low = [108, 109, 108, 90]
    close = [110, 111, 109, close_value]
    long_, short = run_signal(high, low, close, offset_ticks=2)
    assert long_.tolist() == [False, False, False, expected_long]
    assert short.tolist() == [False, False, False, expected_short]


def test_min_width_at_exact_limit():
    high = [110, 112, 111, 130]
    wide_low = [105, 102, 104, 90]
    narrow_low = [105, 103, 104, 90]
    close = [110, 111, 109, 113]
    long_, short = run_signal(high, wide_low, close, min_width_points=10, point=1)
    assert long_.tolist() == [False, False, False, True]
    assert short.tolist() == [False] * 4
    long_, short = run_signal(high, narrow_low, close, min_width_points=10, point=1)
    assert long_.tolist() == [False] * 4
    assert short.tolist() == [False] * 4


def test_point_scales_min_width():
    high = [10100, 10200, 10150, 10300]
    low = [10050, 10000, 10020, 9900]
    close = [10100, 10150, 10120, 10250]
    long_, short = run_signal(high, low, close, min_width_points=2, point=100)
    assert long_.tolist() == [False, False, False, True]
    low_narrow = [10050, 10001, 10020, 9900]
    long_, short = run_signal(high, low_narrow, close, min_width_points=2, point=100)
    assert long_.tolist() == [False] * 4
    long_, short = run_signal(high, low_narrow, close, min_width_points=2, point=1)
    assert long_.tolist() == [False, False, False, True]


@pytest.mark.parametrize(
    "close_value,expected_long,expected_short",
    [
        (10250, False, False),
        (10251, True, False),
        (9950, False, False),
        (9949, False, True),
    ],
)
def test_tick_and_point_different_from_one(close_value, expected_long, expected_short):
    high = [10100, 10200, 10150, 10400]
    low = [10050, 10000, 10020, 9800]
    close = [10100, 10150, 10120, close_value]
    long_, short = run_signal(
        high,
        low,
        close,
        tick=25,
        point=100,
        offset_ticks=2,
        min_width_points=2,
    )
    assert long_.tolist() == [False, False, False, expected_long]
    assert short.tolist() == [False, False, False, expected_short]


def test_consecutive_run_signals_once():
    high = [10, 11, 12, 15, 16, 17, 18, 20]
    low = [5, 6, 7, 8, 9, 10, 11, 12]
    close = [9, 10, 11, 13, 16, 17, 14, 19]
    long_, short = run_signal(high, low, close)
    assert long_.tolist() == [False, False, False, True, False, False, False, True]
    assert short.tolist() == [False] * 8
    high_short = [20, 21, 22, 19, 18, 17, 16, 14]
    low_short = [15, 14, 13, 11, 10, 9, 8, 7]
    close_short = [16, 15, 14, 10, 7, 5, 12, 2]
    long_, short = run_signal(high_short, low_short, close_short)
    assert long_.tolist() == [False] * 8
    assert short.tolist() == [False, False, False, True, False, False, False, True]


def test_run_after_invalid_channel():
    high = [80, 100, 100, 110, 120, 130]
    low = [50, 95, 95, 105, 105, 110]
    close = [70, 98, 99, 110, 115, 125]
    long_, short = run_signal(high, low, close, min_width_points=20, point=1)
    assert long_.tolist() == [False, False, False, True, False, True]
    assert short.tolist() == [False] * 6


def test_channel_includes_candles_of_previous_day():
    high = [200, 90, 90, 210]
    low = [50, 60, 70, 70]
    close = [80, 70, 80, 205]
    long_, short = run_signal(high, low, close)
    assert long_.tolist() == [False, False, False, True]
    assert short.tolist() == [False] * 4


def test_first_candles_never_signal():
    high = [10, 11, 12, 13, 14]
    low = [5, 6, 7, 8, 9]
    close = [10, 11, 12, 14, 10]
    long_, short = run_signal(high, low, close, channel_period=3)
    assert long_.tolist() == [False, False, False, True, False]
    assert short.tolist() == [False] * 5


@pytest.mark.parametrize(
    "high,low,close,period",
    [
        ([10, 11], [5, 4], [11, 3], 3),
        ([10, 11, 12], [5, 6, 7], [10, 10, 20], 3),
        ([10, 11, 12], [5, 6, 7], [1, 1, 1], 5),
    ],
)
def test_fewer_or_equal_candles_than_period_never_signal(high, low, close, period):
    long_, short = run_signal(high, low, close, channel_period=period)
    assert long_.shape == (len(close),)
    assert long_.tolist() == [False] * len(close)
    assert short.tolist() == [False] * len(close)


def test_empty_arrays():
    long_, short = run_signal([], [], [])
    assert long_.shape == (0,)
    assert short.shape == (0,)
    assert long_.dtype == np.bool_
    assert short.dtype == np.bool_


@pytest.mark.parametrize(
    "seed,size,period,offset,min_width,tick,point",
    [
        (1, 600, 3, 0, 0, 5, 1),
        (2, 600, 5, 2, 0, 25, 100),
        (3, 800, 20, 1, 15, 5, 1),
        (4, 900, 37, 3, 5, 25, 100),
        (5, 1500, 400, 1, 0, 5, 1),
        (6, 399, 400, 0, 0, 5, 1),
        (7, 600, 1, 1, 10, 5, 1),
        (8, 100, (1 << 63) - 1, 0, 0, 5, 1),
    ],
)
def test_fast_equals_naive_on_random_data(
    seed, size, period, offset, min_width, tick, point
):
    data = random_bars(seed, size)
    fast_long, fast_short = channel_breakout.signal(
        *data, tick, point, period, offset, min_width
    )
    slow_long, slow_short = naive_signal(*data, tick, point, period, offset, min_width)
    assert fast_long.dtype == np.bool_
    assert fast_short.dtype == np.bool_
    assert np.array_equal(fast_long, slow_long)
    assert np.array_equal(fast_short, slow_short)


def test_period_one_signals_each_bar():
    high = [10, 11, 12, 13]
    low = [5, 6, 7, 8]
    close = [9, 12, 11, 14]
    long_, short = run_signal(high, low, close, channel_period=1)
    assert long_.tolist() == [False, True, False, True]
    assert short.tolist() == [False, False, False, False]


@pytest.mark.parametrize(
    "tick,point,offset_ticks,min_width_points",
    [
        (4, 4, 1 << 62, 1 << 62),
        (5, 100, (1 << 63) - 1, (1 << 63) - 1),
        (1, 1, (1 << 63) - 1, (1 << 63) - 1),
        (5, 100, (1 << 63) // 5, (1 << 63) // 100),
    ],
)
def test_extreme_offset_and_width_match_naive(
    tick, point, offset_ticks, min_width_points
):
    data = random_bars(11, 120)
    fast_long, fast_short = channel_breakout.signal(
        *data, tick, point, 3, offset_ticks, min_width_points
    )
    slow_long, slow_short = naive_signal(
        *data, tick, point, 3, offset_ticks, min_width_points
    )
    assert not fast_long.any()
    assert not fast_short.any()
    assert np.array_equal(fast_long, slow_long)
    assert np.array_equal(fast_short, slow_short)
