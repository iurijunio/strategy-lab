import numpy as np
import pytest

from trading_core.contracts.errors import ContractError
from trading_core.contracts.trades import ExitReason
from trading_core.engine.run import Signals, execute


def test_signal_on_last_bar_of_day_does_not_enter_next_day(
    SIMPLE, bars_span, make_rules, make_signals
):
    bars = bars_span(
        [
            ("2026-03-02T10:00", 100, 101, 99, 100),
            ("2026-03-02T10:01", 100, 101, 99, 100),
            ("2026-03-03T10:00", 200, 201, 199, 200),
            ("2026-03-03T10:01", 200, 201, 199, 200),
        ]
    )
    result = execute(make_signals(4, entry_long=[1]), bars, make_rules(), SIMPLE)
    assert len(result) == 0
    assert result.overflow is False


def test_signal_bar_before_entry_start_is_blocked(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [599, 600, 601],
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)],
    )
    rules = make_rules(entry_start=600, entry_end=610, forced_close=620)
    result = execute(make_signals(3, entry_long=[0]), bars, rules, SIMPLE)
    assert len(result) == 0


def test_signal_on_disallowed_weekday_is_blocked(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601],
        [(100, 101, 99, 100), (100, 101, 99, 100)],
        day="2026-03-07",
    )
    result = execute(make_signals(2, entry_long=[0]), bars, make_rules(), SIMPLE)
    assert len(result) == 0


def test_window_ends_are_inclusive(SIMPLE, bars_at, make_rules, make_signals, stamp):
    bars = bars_at(
        [600, 601, 602],
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)],
    )
    rules = make_rules(entry_start=600, entry_end=601, forced_close=610)
    result = execute(make_signals(3, entry_long=[0]), bars, rules, SIMPLE)
    assert len(result) == 1
    assert result.entry_ts.tolist() == [stamp("2026-03-02", 601)]
    assert result.exit_reason.tolist() == [int(ExitReason.CLOSE_TIME)]


def test_signal_on_entry_end_cannot_enter_outside_window(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602],
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)],
    )
    rules = make_rules(entry_start=600, entry_end=601, forced_close=610)
    result = execute(make_signals(3, entry_long=[1]), bars, rules, SIMPLE)
    assert len(result) == 0


def test_exit_signal_is_not_subject_to_entry_window(
    SIMPLE, bars_at, make_rules, make_signals, stamp
):
    bars = bars_at(
        [600, 601, 602, 603, 604],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (101, 102, 100, 101),
            (110, 111, 109, 110),
            (110, 111, 109, 110),
        ],
    )
    rules = make_rules(entry_start=600, entry_end=601, forced_close=610)
    result = execute(
        make_signals(5, entry_long=[0], entry_short=[2]),
        bars,
        rules,
        SIMPLE,
    )
    assert len(result) == 1
    assert result.entry_ts.tolist() == [stamp("2026-03-02", 601)]
    assert result.exit_ts.tolist() == [stamp("2026-03-02", 603)]
    assert result.exit_reason.tolist() == [int(ExitReason.SIGNAL)]
    assert result.entry_price.tolist() == [101]
    assert result.exit_price.tolist() == [109]


def test_reverse_closes_and_opens_at_same_open(
    SIMPLE, bars_at, make_rules, make_signals, stamp
):
    bars = bars_at(
        [600, 601, 602, 603, 604],
        [
            (999, 1000, 998, 999),
            (1000, 1001, 999, 1000),
            (1000, 1001, 999, 1000),
            (1005, 1006, 1004, 1005),
            (1000, 1002, 999, 1001),
        ],
    )
    rules = make_rules(
        exit_mode="reverse",
        direction="both",
        entry_start=600,
        entry_end=610,
        forced_close=620,
    )
    result = execute(
        make_signals(5, entry_long=[0], entry_short=[2]),
        bars,
        rules,
        SIMPLE,
    )
    assert len(result) == 2
    assert result.side.tolist() == [1, -1]
    assert result.entry_ts.tolist() == [
        stamp("2026-03-02", 601),
        stamp("2026-03-02", 603),
    ]
    assert result.exit_ts.tolist() == [
        stamp("2026-03-02", 603),
        stamp("2026-03-02", 604),
    ]
    assert result.entry_price.tolist() == [1001, 1004]
    assert result.exit_price.tolist() == [1004, 1002]
    assert result.exit_reason.tolist() == [
        int(ExitReason.SIGNAL),
        int(ExitReason.CLOSE_TIME),
    ]
    assert result.mae.tolist() == [-2, -2]
    assert result.mfe.tolist() == [0, 5]
    assert result.stop_price.tolist() == [0, 0]
    assert result.target_price.tolist() == [0, 0]
    assert result.group_id.tolist() == [0, 1]
    assert result.gross.tolist() == [6.0, 4.0]
    assert result.costs.tolist() == [3.0, 3.0]
    assert result.net.tolist() == [3.0, 1.0]


def test_direction_long_filters_entry_but_opposite_signal_closes_long(
    SIMPLE, bars_at, make_rules, make_signals, stamp
):
    bars = bars_at(
        [600, 601, 602, 603, 604],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (110, 111, 109, 110),
            (110, 111, 109, 110),
            (110, 111, 109, 110),
        ],
    )
    rules = make_rules(direction="long")
    result = execute(
        make_signals(5, entry_long=[0], entry_short=[1]),
        bars,
        rules,
        SIMPLE,
    )
    assert len(result) == 1
    assert result.side.tolist() == [1]
    assert result.entry_ts.tolist() == [stamp("2026-03-02", 601)]
    assert result.exit_ts.tolist() == [stamp("2026-03-02", 602)]
    assert result.entry_price.tolist() == [101]
    assert result.exit_price.tolist() == [109]
    assert result.exit_reason.tolist() == [int(ExitReason.SIGNAL)]


def test_direction_short_filters_entry_but_opposite_signal_closes_short(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602, 603, 604],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (110, 111, 109, 110),
            (110, 111, 109, 110),
            (110, 111, 109, 110),
        ],
    )
    rules = make_rules(direction="short")
    result = execute(
        make_signals(5, entry_short=[0], entry_long=[1]),
        bars,
        rules,
        SIMPLE,
    )
    assert len(result) == 1
    assert result.side.tolist() == [-1]
    assert result.entry_price.tolist() == [99]
    assert result.exit_price.tolist() == [111]
    assert result.exit_reason.tolist() == [int(ExitReason.SIGNAL)]


@pytest.mark.parametrize(
    "direction,signals",
    [
        ("long", {"entry_short": [0]}),
        ("short", {"entry_long": [0]}),
    ],
)
def test_direction_blocks_opposite_entries_when_flat(
    direction, signals, SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602],
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)],
    )
    result = execute(
        make_signals(3, **signals),
        bars,
        make_rules(direction=direction),
        SIMPLE,
    )
    assert len(result) == 0


def test_execute_own_exit_requires_signal_exits(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602],
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)],
    )
    rules = make_rules(exit_mode="own_exit")
    with pytest.raises(ContractError) as exc:
        execute(make_signals(3, entry_long=[0]), bars, rules, SIMPLE)
    assert exc.value.reason == "own_exit_unavailable"
    assert exc.value.field == "exit_mode"


THREE_BARS = ([600, 601, 602], [(100, 101, 99, 100)] * 3)


@pytest.mark.parametrize("size", [1, 2, 4])
def test_signals_of_another_length_are_refused(
    size, SIMPLE, bars_at, make_rules, make_signals
):
    with pytest.raises(ContractError) as exc:
        execute(
            make_signals(size, entry_long=[0]),
            bars_at(*THREE_BARS),
            make_rules(),
            SIMPLE,
        )
    assert (exc.value.reason, exc.value.field) == ("wrong_length", "signals")


@pytest.mark.parametrize("name", ["exit_long", "exit_short"])
def test_exit_signals_of_another_length_are_refused(name, SIMPLE, bars_at, make_rules):
    arrays = {
        field: np.zeros(3, dtype=np.bool_)
        for field in ("entry_long", "entry_short", "exit_long", "exit_short")
    }
    arrays[name] = np.zeros(2, dtype=np.bool_)
    with pytest.raises(ContractError) as exc:
        execute(
            Signals(**arrays),
            bars_at(*THREE_BARS),
            make_rules(exit_mode="own_exit"),
            SIMPLE,
        )
    assert (exc.value.reason, exc.value.field) == ("wrong_length", "signals")


@pytest.mark.parametrize("name", ["open", "high", "low", "close"])
def test_candle_columns_of_another_length_are_refused(
    name, SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(*THREE_BARS)
    bars[name] = bars[name][:2]
    with pytest.raises(ContractError) as exc:
        execute(make_signals(3, entry_long=[0]), bars, make_rules(), SIMPLE)
    assert (exc.value.reason, exc.value.field) == ("wrong_length", "bars")
