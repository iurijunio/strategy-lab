from types import SimpleNamespace

import numpy as np
import pytest
from numba import njit

from trading_core.contracts.errors import ContractError
from trading_core.engine.fast_types import to_signal_set
from trading_core.engine.function_check import check_signal
from trading_core.engine.run import compute_signals

THREE_BARS = ([600, 601, 602], [(10, 11, 9, 10)] * 3)


@njit(nogil=True)
def signal_that_writes(open_, high, low, close, volume, tick, point):
    close[0] = 0
    return close > open_, close < open_


@njit(nogil=True)
def signal_that_reads(open_, high, low, close, volume, tick, point):
    return close > open_, close < open_


def test_strategy_that_changes_candles_is_refused(make_strategy):
    with pytest.raises(ContractError) as exc:
        check_signal(make_strategy(signal_that_writes))
    assert (exc.value.reason, exc.value.field) == ("compile_failed", "signal")


def test_strategy_receives_read_only_candles(SIMPLE, bars_at, make_strategy):
    seen = []

    def signal(open_, high, low, close, volume, tick, point):
        seen.extend(
            array.flags.writeable for array in (open_, high, low, close, volume)
        )
        return close > open_, close < open_

    bars = bars_at(*THREE_BARS)
    compute_signals(make_strategy(signal), {}, bars, 1, SIMPLE)
    assert seen == [False] * 5
    assert bars["close"].flags.writeable


def test_checked_signal_is_not_compiled_again_when_it_runs(
    SIMPLE, bars_at, make_strategy
):
    strategy = make_strategy(signal_that_reads)
    check_signal(strategy)
    compute_signals(strategy, {}, bars_at(*THREE_BARS), 1, SIMPLE)
    assert len(signal_that_reads.signatures) == 1


def test_unknown_signal_type_is_refused():
    indices = np.array([1], dtype=np.int64)
    unknown = SimpleNamespace(
        entry_long=indices, entry_short=indices, exit_long=indices, exit_short=indices
    )
    with pytest.raises(TypeError):
        to_signal_set(unknown)
