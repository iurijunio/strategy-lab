from trading_core.contracts.trades import ExitReason
from trading_core.engine.run import execute


def test_long_stop_exit_hand_values(SIMPLE, bars_at, make_rules, make_signals, stamp):
    bars = bars_at(
        [600, 601, 602],
        [(1000, 1001, 999, 1000), (1000, 1005, 995, 1002), (1000, 1000, 990, 995)],
    )
    result = execute(
        make_signals(3, entry_long=[0]),
        bars,
        make_rules(stop_points=10, target_multiple=2.0),
        SIMPLE,
    )
    assert len(result) == 1
    assert result.overflow is False
    assert result.entry_ts.tolist() == [stamp("2026-03-02", 601)]
    assert result.exit_ts.tolist() == [stamp("2026-03-02", 602)]
    assert result.side.tolist() == [1]
    assert result.entry_price.tolist() == [1001]
    assert result.exit_price.tolist() == [990]
    assert result.contracts.tolist() == [1]
    assert result.exit_reason.tolist() == [int(ExitReason.STOP)]
    assert result.gross.tolist() == [-22.0]
    assert result.costs.tolist() == [3.0]
    assert result.net.tolist() == [-25.0]
    assert result.ambiguous.tolist() == [False]
    assert result.group_id.tolist() == [0]
    assert result.mae.tolist() == [-11]
    assert result.mfe.tolist() == [4]
    assert result.stop_price.tolist() == [991]
    assert result.target_price.tolist() == [1021]


def test_long_target_touch_and_target_slippage(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602],
        [(1000, 1001, 999, 1000), (1000, 1005, 995, 1002), (1000, 1021, 995, 1015)],
    )
    result = execute(
        make_signals(3, entry_long=[0]),
        bars,
        make_rules(stop_points=10, target_multiple=2.0),
        SIMPLE,
    )
    assert len(result) == 1
    assert result.entry_price.tolist() == [1001]
    assert result.exit_price.tolist() == [1020]
    assert result.exit_reason.tolist() == [int(ExitReason.TARGET)]
    assert result.gross.tolist() == [38.0]
    assert result.costs.tolist() == [3.0]
    assert result.net.tolist() == [35.0]
    assert result.mae.tolist() == [-6]
    assert result.mfe.tolist() == [20]
    assert result.stop_price.tolist() == [991]
    assert result.target_price.tolist() == [1021]
    assert result.ambiguous.tolist() == [False]


def test_short_stop_exit_hand_values(SIMPLE, bars_at, make_rules, make_signals, stamp):
    bars = bars_at(
        [600, 601, 602],
        [(1000, 1001, 999, 1000), (1000, 1002, 996, 999), (1000, 1010, 995, 1000)],
    )
    result = execute(
        make_signals(3, entry_short=[0]),
        bars,
        make_rules(stop_points=10),
        SIMPLE,
    )
    assert len(result) == 1
    assert result.entry_ts.tolist() == [stamp("2026-03-02", 601)]
    assert result.exit_ts.tolist() == [stamp("2026-03-02", 602)]
    assert result.side.tolist() == [-1]
    assert result.entry_price.tolist() == [999]
    assert result.exit_price.tolist() == [1010]
    assert result.exit_reason.tolist() == [int(ExitReason.STOP)]
    assert result.gross.tolist() == [-22.0]
    assert result.costs.tolist() == [3.0]
    assert result.net.tolist() == [-25.0]
    assert result.mae.tolist() == [-11]
    assert result.mfe.tolist() == [4]
    assert result.stop_price.tolist() == [1009]
    assert result.target_price.tolist() == [0]


def test_short_target_touch_and_target_slippage(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602],
        [(1000, 1001, 999, 1000), (1000, 1005, 995, 1000), (1000, 1005, 979, 985)],
    )
    result = execute(
        make_signals(3, entry_short=[0]),
        bars,
        make_rules(stop_points=10, target_multiple=2.0),
        SIMPLE,
    )
    assert len(result) == 1
    assert result.entry_price.tolist() == [999]
    assert result.exit_price.tolist() == [980]
    assert result.exit_reason.tolist() == [int(ExitReason.TARGET)]
    assert result.gross.tolist() == [38.0]
    assert result.costs.tolist() == [3.0]
    assert result.net.tolist() == [35.0]
    assert result.mae.tolist() == [-6]
    assert result.mfe.tolist() == [20]
    assert result.stop_price.tolist() == [1009]
    assert result.target_price.tolist() == [979]


def test_long_gap_beyond_stop_and_beyond_target(
    SIMPLE, bars_at, make_rules, make_signals
):
    stop_bars = bars_at(
        [600, 601, 602],
        [(1000, 1001, 999, 1000), (1000, 1005, 995, 1002), (980, 990, 979, 985)],
    )
    stopped = execute(
        make_signals(3, entry_long=[0]),
        stop_bars,
        make_rules(stop_points=10, target_multiple=2.0),
        SIMPLE,
    )
    assert stopped.exit_price.tolist() == [979]
    assert stopped.exit_reason.tolist() == [int(ExitReason.STOP)]
    assert stopped.mae.tolist() == [-22]
    assert stopped.mfe.tolist() == [4]
    target_bars = bars_at(
        [600, 601, 602],
        [(1000, 1001, 999, 1000), (1000, 1005, 995, 1002), (1030, 1035, 1025, 1030)],
    )
    targeted = execute(
        make_signals(3, entry_long=[0]),
        target_bars,
        make_rules(stop_points=10, target_multiple=2.0),
        SIMPLE,
    )
    assert targeted.exit_price.tolist() == [1029]
    assert targeted.exit_reason.tolist() == [int(ExitReason.TARGET)]
    assert targeted.mae.tolist() == [-6]
    assert targeted.mfe.tolist() == [34]


def test_short_gap_beyond_stop_and_beyond_target(
    SIMPLE, bars_at, make_rules, make_signals
):
    stop_bars = bars_at(
        [600, 601, 602],
        [(1000, 1001, 999, 1000), (1000, 1002, 996, 999), (1020, 1025, 1015, 1020)],
    )
    stopped = execute(
        make_signals(3, entry_short=[0]),
        stop_bars,
        make_rules(stop_points=10),
        SIMPLE,
    )
    assert stopped.exit_price.tolist() == [1021]
    assert stopped.exit_reason.tolist() == [int(ExitReason.STOP)]
    assert stopped.mae.tolist() == [-26]
    assert stopped.mfe.tolist() == [3]
    target_bars = bars_at(
        [600, 601, 602],
        [(1000, 1001, 999, 1000), (1000, 1002, 996, 999), (970, 975, 965, 970)],
    )
    targeted = execute(
        make_signals(3, entry_short=[0]),
        target_bars,
        make_rules(stop_points=10, target_multiple=2.0),
        SIMPLE,
    )
    assert targeted.exit_price.tolist() == [971]
    assert targeted.exit_reason.tolist() == [int(ExitReason.TARGET)]
    assert targeted.mae.tolist() == [-3]
    assert targeted.mfe.tolist() == [34]


def test_ambiguous_stop_wins_even_above_target_gap(
    SIMPLE, bars_at, make_rules, make_signals
):
    bars = bars_at(
        [600, 601, 602],
        [(1000, 1001, 999, 1000), (1000, 1005, 995, 1002), (1030, 1035, 985, 990)],
    )
    result = execute(
        make_signals(3, entry_long=[0]),
        bars,
        make_rules(stop_points=10, target_multiple=2.0),
        SIMPLE,
    )
    assert len(result) == 1
    assert result.ambiguous.tolist() == [True]
    assert result.exit_reason.tolist() == [int(ExitReason.STOP)]
    assert result.exit_price.tolist() == [990]
    assert result.mae.tolist() == [-16]
    assert result.mfe.tolist() == [34]
    assert result.stop_price.tolist() == [991]
    assert result.target_price.tolist() == [1021]
    assert result.record(0).ambiguous is True


def test_signal_exit_long_preserves_levels_and_skips_exit_bar(
    SIMPLE, bars_at, make_rules, make_signals, stamp
):
    bars = bars_at(
        [600, 601, 602, 603],
        [
            (1000, 1001, 999, 1000),
            (1000, 1005, 998, 1001),
            (1010, 1015, 1005, 1012),
            (1010, 2000, 1, 1010),
        ],
    )
    result = execute(
        make_signals(4, entry_long=[0], entry_short=[2]),
        bars,
        make_rules(stop_points=10, target_multiple=2.0),
        SIMPLE,
    )
    assert len(result) == 1
    assert result.entry_ts.tolist() == [stamp("2026-03-02", 601)]
    assert result.exit_ts.tolist() == [stamp("2026-03-02", 603)]
    assert result.side.tolist() == [1]
    assert result.entry_price.tolist() == [1001]
    assert result.exit_price.tolist() == [1009]
    assert result.exit_reason.tolist() == [int(ExitReason.SIGNAL)]
    assert result.mae.tolist() == [-3]
    assert result.mfe.tolist() == [14]
    assert result.stop_price.tolist() == [991]
    assert result.target_price.tolist() == [1021]
    assert result.gross.tolist() == [16.0]
    assert result.costs.tolist() == [3.0]
    assert result.net.tolist() == [13.0]


def test_forced_close_last_bar_when_no_bar_at_close_minute(
    SIMPLE, bars_at, make_rules, make_signals, stamp
):
    bars = bars_at(
        [600, 601, 602, 603],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (100, 102, 98, 101),
            (101, 103, 97, 102),
        ],
    )
    rules = make_rules(
        entry_start=600,
        entry_end=610,
        forced_close=612,
        stop_points=10,
        target_multiple=2.0,
    )
    result = execute(make_signals(4, entry_long=[0]), bars, rules, SIMPLE)
    assert len(result) == 1
    assert result.entry_ts.tolist() == [stamp("2026-03-02", 601)]
    assert result.exit_ts.tolist() == [stamp("2026-03-02", 603)]
    assert result.entry_price.tolist() == [101]
    assert result.exit_price.tolist() == [101]
    assert result.exit_reason.tolist() == [int(ExitReason.CLOSE_TIME)]
    assert result.mae.tolist() == [-4]
    assert result.mfe.tolist() == [2]
    assert result.stop_price.tolist() == [91]
    assert result.target_price.tolist() == [121]
    assert result.ambiguous.tolist() == [False]


def test_forced_close_first_bar_at_or_after_close_minute(
    SIMPLE, bars_at, make_rules, make_signals, stamp
):
    bars = bars_at(
        [600, 601, 602, 603, 604],
        [
            (100, 101, 99, 100),
            (100, 101, 99, 100),
            (100, 106, 98, 105),
            (105, 106, 104, 105),
            (105, 106, 104, 105),
        ],
    )
    rules = make_rules(entry_start=600, entry_end=601, forced_close=602)
    result = execute(make_signals(5, entry_long=[0]), bars, rules, SIMPLE)
    assert len(result) == 1
    assert result.entry_ts.tolist() == [stamp("2026-03-02", 601)]
    assert result.exit_ts.tolist() == [stamp("2026-03-02", 602)]
    assert result.entry_price.tolist() == [101]
    assert result.exit_price.tolist() == [104]
    assert result.exit_reason.tolist() == [int(ExitReason.CLOSE_TIME)]
    assert result.mae.tolist() == [-3]
    assert result.mfe.tolist() == [5]
