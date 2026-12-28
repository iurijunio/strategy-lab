from functools import cache

import numpy as np

from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import StrategyDeclaration

PARAMS = (
    ParamSpec(
        name="channel_period",
        label="Período do canal",
        kind="signal",
        type="int",
        min=1,
        max=None,
        default=20,
        step=1,
        step_mode="fixed",
    ),
    ParamSpec(
        name="offset_ticks",
        label="Folga do rompimento (ticks)",
        kind="signal",
        type="int",
        min=0,
        max=None,
        default=1,
        step=1,
        step_mode="fixed",
    ),
    ParamSpec(
        name="min_width_points",
        label="Amplitude mínima do canal (pontos)",
        kind="signal",
        type="int",
        min=0,
        max=None,
        default=0,
        step=50,
        step_mode="fixed",
    ),
)


def warmup(values):
    return int(values["channel_period"])


declaration = StrategyDeclaration(
    name="channel_breakout",
    label="Rompimento de canal",
    params=PARAMS,
    warmup=warmup,
)


def _signal(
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
    if size == 0 or channel_period <= 0:
        return long_, short
    max_queue = np.empty(size, dtype=np.int64)
    min_queue = np.empty(size, dtype=np.int64)
    max_head = 0
    max_tail = 0
    min_head = 0
    min_tail = 0
    limit = (1 << 63) - 1
    bottom_limit = -(1 << 63)
    offset_overflow = offset_ticks > limit // tick
    width_overflow = min_width_points > limit // point
    offset = limit if offset_overflow else offset_ticks * tick
    minimum = limit if width_overflow else min_width_points * point
    previous_long = False
    previous_short = False
    for index in range(size):
        if index > 0:
            previous = index - 1
            previous_high = high[previous]
            while (
                max_tail > max_head and high[max_queue[max_tail - 1]] <= previous_high
            ):
                max_tail -= 1
            max_queue[max_tail] = previous
            max_tail += 1
            while max_head < max_tail and max_queue[max_head] < index - channel_period:
                max_head += 1
            previous_low = low[previous]
            while min_tail > min_head and low[min_queue[min_tail - 1]] >= previous_low:
                min_tail -= 1
            min_queue[min_tail] = previous
            min_tail += 1
            while min_head < min_tail and min_queue[min_head] < index - channel_period:
                min_head += 1
        if index < channel_period:
            previous_long = False
            previous_short = False
            continue
        top = high[max_queue[max_head]]
        bottom = low[min_queue[min_head]]
        valid = not width_overflow and (top - bottom) >= minimum
        cond_long = False
        cond_short = False
        if valid and not offset_overflow:
            if top <= limit - offset:
                cond_long = close[index] > top + offset
            if bottom >= bottom_limit + offset:
                cond_short = close[index] < bottom - offset
        long_[index] = cond_long and not previous_long
        short[index] = cond_short and not previous_short
        previous_long = cond_long
        previous_short = cond_short
    return long_, short


@cache
def build_strategy():
    from numba import njit

    return declaration.with_signal(njit(nogil=True)(_signal))


def __getattr__(name):
    if name == "signal":
        return build_strategy().signal
    if name == "strategy":
        return build_strategy()
    raise AttributeError(name)
