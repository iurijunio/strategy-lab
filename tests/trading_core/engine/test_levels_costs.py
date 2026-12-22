import numpy as np
import pytest

from trading_core.contracts.errors import ContractError
from trading_core.contracts.trades import FIELDS, ExitReason
from trading_core.engine.run import execute


def assert_prefix(part, full, length):
    assert len(part) == length
    for name in FIELDS:
        assert np.array_equal(getattr(part, name), getattr(full, name)[:length])


def test_percent_stop_uses_entry_open_without_slippage_and_freezes(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602],
        [
            (250, 251, 249, 250),
            (250, 252, 250, 251),
            (9000, 9000, 249, 8000),
        ],
    )
    rules = make_rules(stop_percent=1.0, target_multiple=2.0)
    result = execute(make_signals(3, entry_long=[0]), bars, rules, SIMPLE)
    assert len(result) == 1
    assert result.entry_price.tolist() == [251]
    assert result.exit_price.tolist() == [248]
    assert result.exit_reason.tolist() == [int(ExitReason.STOP)]
    assert result.stop_price.tolist() == [249]
    assert result.target_price.tolist() == [255]
    assert result.mae.tolist() == [-2]
    assert result.mfe.tolist() == [8749]
    assert result.ambiguous.tolist() == [True]


def test_price_scale_100_hand_values(CENTS, bars_at, make_rules, make_signals):
    bars = bars_at(
        [600, 601, 602],
        [
            (10000, 10010, 9990, 10000),
            (10000, 10050, 9950, 10000),
            (10000, 10400, 9950, 10300),
        ],
    )
    rules = make_rules(stop_points=2, target_multiple=1.5)
    result = execute(make_signals(3, entry_long=[0]), bars, rules, CENTS)
    assert len(result) == 1
    assert result.entry_price.tolist() == [10025]
    assert result.exit_price.tolist() == [10300]
    assert result.exit_reason.tolist() == [int(ExitReason.TARGET)]
    assert result.stop_price.tolist() == [9825]
    assert result.target_price.tolist() == [10325]
    assert result.mae.tolist() == [-75]
    assert result.mfe.tolist() == [375]
    assert result.gross.tolist() == [13.75]
    assert result.costs.tolist() == [1.5]
    assert result.net.tolist() == [12.25]


@pytest.mark.parametrize(
    "contracts,expected_gross,expected_costs,expected_net",
    [(1, 20.0, 3.0, 17.0), (2, 40.0, 6.0, 34.0), (3, 60.0, 9.0, 51.0)],
)
def test_costs_with_one_and_more_contracts(
    contracts,
    expected_gross,
    expected_costs,
    expected_net,
    SIMPLE,
    bars_at,
    make_rules,
    make_signals,
):
    bars = bars_at(
        [600, 601, 602],
        [
            (1000, 1001, 999, 1000),
            (1000, 1001, 999, 1000),
            (1005, 1010, 1004, 1010),
        ],
    )
    rules = make_rules(slippage_ticks=0, contracts=contracts)
    result = execute(make_signals(3, entry_long=[0]), bars, rules, SIMPLE)
    assert len(result) == 1
    assert result.contracts.tolist() == [contracts]
    assert result.gross.tolist() == [expected_gross]
    assert result.costs.tolist() == [expected_costs]
    assert result.net.tolist() == [expected_net]
    assert result.stop_price.tolist() == [0]
    assert result.target_price.tolist() == [0]
    assert result.record(0).stop_price is None
    assert result.record(0).target_price is None


def test_check_instrument_refuses_stop_off_tick(
    SIMPLE, bars_at, make_rules, make_signals
):
    instrument = SIMPLE.model_copy(update={"tick_size": 2})
    bars = bars_at(
        [600, 601],
        [(100, 101, 99, 100), (100, 101, 99, 100)],
    )
    rules = make_rules(stop_points=3)
    with pytest.raises(ContractError) as exc:
        execute(make_signals(2, entry_long=[0]), bars, rules, instrument)
    assert exc.value.reason == "stop_not_on_tick"
    assert exc.value.field == "stop_points"


def overflow_fixture(bars_span, make_signals):
    bars = bars_span(
        [
            ("2026-03-02T10:00", 100, 101, 99, 100),
            ("2026-03-02T10:01", 100, 101, 99, 100),
            ("2026-03-02T10:02", 102, 103, 101, 102),
            ("2026-03-03T10:00", 100, 101, 99, 100),
            ("2026-03-03T10:01", 100, 101, 99, 100),
            ("2026-03-03T10:02", 100, 101, 94, 95),
            ("2026-03-04T10:00", 100, 101, 99, 100),
            ("2026-03-04T10:01", 100, 101, 99, 100),
            ("2026-03-04T10:02", 102, 103, 101, 102),
            ("2026-03-05T10:00", 100, 101, 99, 100),
            ("2026-03-05T10:01", 100, 101, 99, 102),
        ]
    )
    signals = make_signals(11, entry_long=[0, 3, 6, 9], entry_short=[1, 7])
    return bars, signals


def test_overflow_exact_capacity_and_each_write_point(
    SIMPLE, make_rules, bars_span, make_signals
):
    bars, signals = overflow_fixture(bars_span, make_signals)
    base = make_rules(stop_points=5, slippage_ticks=0, capacity=4)
    full = execute(signals, bars, base, SIMPLE)
    assert full.overflow is False
    assert len(full) == 4
    assert full.exit_reason.tolist() == [
        int(ExitReason.SIGNAL),
        int(ExitReason.STOP),
        int(ExitReason.SIGNAL),
        int(ExitReason.CLOSE_TIME),
    ]
    assert full.entry_price.tolist() == [100, 100, 100, 100]
    assert full.exit_price.tolist() == [102, 95, 102, 102]
    assert full.group_id.tolist() == [0, 1, 2, 3]
    assert full.entry_ts.tolist() == [
        np.datetime64("2026-03-02T10:01", "us"),
        np.datetime64("2026-03-03T10:01", "us"),
        np.datetime64("2026-03-04T10:01", "us"),
        np.datetime64("2026-03-05T10:01", "us"),
    ]
    assert full.exit_ts.tolist() == [
        np.datetime64("2026-03-02T10:02", "us"),
        np.datetime64("2026-03-03T10:02", "us"),
        np.datetime64("2026-03-04T10:02", "us"),
        np.datetime64("2026-03-05T10:01", "us"),
    ]
    for capacity in (1, 2, 3):
        rules = make_rules(stop_points=5, slippage_ticks=0, capacity=capacity)
        part = execute(signals, bars, rules, SIMPLE)
        assert part.overflow is True
        assert_prefix(part, full, capacity)
    bigger = make_rules(stop_points=5, slippage_ticks=0, capacity=5)
    roomy = execute(signals, bars, bigger, SIMPLE)
    assert roomy.overflow is False
    assert_prefix(roomy, full, 4)
