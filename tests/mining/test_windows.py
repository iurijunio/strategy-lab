import numpy as np
import pytest

from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.windows import window_starts
from trading_core.engine.regions_grid import prepare_grid


def minutes(text):
    hours, mins = text.split(":")
    return int(hours) * 60 + int(mins)


def test_win_like_window_starts():
    starts = window_starts("09:00", "18:00", 30)
    assert len(starts) == 18
    assert starts[0] == "09:00"
    assert starts[-1] == "17:30"


def test_no_possible_start_is_an_error_with_file_and_field():
    with pytest.raises(SlabError) as info:
        window_starts(
            "09:00",
            "09:20",
            30,
            file="configs/defaults/instruments/win.json",
            field="last_entry_time",
        )
    error = info.value
    assert error.code == "config_invalid_value"
    assert error.file == "configs/defaults/instruments/win.json"
    assert error.field == "last_entry_time"
    assert error.message and error.hint


def test_unaligned_last_entry_time_is_refused():
    with pytest.raises(SlabError) as info:
        window_starts(
            "09:00",
            "18:10",
            30,
            file="configs/defaults/instruments/win.json",
            field="last_entry_time",
        )
    error = info.value
    assert error.code == "config_invalid_value"
    assert error.file == "configs/defaults/instruments/win.json"
    assert error.field == "last_entry_time"


def test_window_starts_agree_with_prepare_grid():
    first = "09:00"
    last = "18:00"
    close = "18:00"
    step = 30
    starts = window_starts(first, last, step)
    for start in starts:
        grid = prepare_grid(
            np.empty(0, dtype="datetime64[us]"),
            np.empty(0, dtype=np.int64),
            start=minutes(start),
            last_entry_time=minutes(last),
            forced_close_time=minutes(close),
            step=step,
            trading_days=(1, 2, 3, 4, 5),
            min_weekdays=2,
        )
        assert grid.end_count == (minutes(last) - minutes(start)) // step
        assert grid.end_count >= 1
