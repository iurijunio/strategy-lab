import numpy as np
import pytest

from trading_core.contracts.errors import ContractError
from trading_core.engine.run import compute_signals, execute


def stamps(*values):
    return np.array([np.datetime64(value, "us") for value in values])


UNSORTED = [
    stamps(
        "2026-03-02T10:01", "2026-03-02T10:00", "2026-03-02T10:02", "2026-03-02T10:03"
    ),
    stamps("2026-03-02T10:00", "2026-03-02T10:00", "2026-03-02T10:01"),
    stamps("2026-03-02T10:00", "NaT", "2026-03-02T10:01"),
    stamps("NaT"),
]


def bars_with(ts):
    count = len(ts)
    return {
        "ts": ts,
        "open": np.full(count, 100, dtype=np.int64),
        "high": np.full(count, 101, dtype=np.int64),
        "low": np.full(count, 99, dtype=np.int64),
        "close": np.full(count, 100, dtype=np.int64),
        "volume": np.ones(count, dtype=np.int64),
    }


@pytest.mark.parametrize("ts", UNSORTED)
def test_compute_signals_refuses_unsorted_or_nat_bars(ts, SIMPLE, make_strategy):
    called = []

    def signal(*args):
        called.append(True)
        return np.zeros(len(ts), dtype=np.bool_), np.zeros(len(ts), dtype=np.bool_)

    strategy = make_strategy(signal)
    with pytest.raises(ContractError) as exc:
        compute_signals(strategy, {}, bars_with(ts), 1, SIMPLE)
    assert (exc.value.reason, exc.value.field) == ("unsorted_bars", "bars")
    assert called == []


@pytest.mark.parametrize("ts", UNSORTED)
def test_execute_refuses_unsorted_or_nat_bars(ts, SIMPLE, make_rules, make_signals):
    with pytest.raises(ContractError) as exc:
        execute(make_signals(len(ts)), bars_with(ts), make_rules(), SIMPLE)
    assert (exc.value.reason, exc.value.field) == ("unsorted_bars", "bars")


def test_single_sorted_bar_is_accepted(SIMPLE, make_rules, make_signals):
    ts = stamps("2026-03-02T10:00")
    result = execute(make_signals(1), bars_with(ts), make_rules(), SIMPLE)
    assert len(result) == 0
