import numpy as np
import pytest

from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.windows import fit_window
from trading_core.engine.regions_grid import prepare_grid


def minutes(text):
    hours, mins = text.split(":")
    return int(hours) * 60 + int(mins)


def test_win_like_window_starts():
    fitted = fit_window("09:00", "18:00", "18:00", 30)
    starts = fitted.window_starts
    assert len(starts) == 18
    assert starts[0] == "09:00"
    assert starts[-1] == "17:30"
    assert fitted.last_entry_time == "18:00"
    assert fitted.forced_close_time == "18:00"
    assert fitted.warnings == ()


def test_misaligned_forced_close_rounds_down_with_warning():
    fitted = fit_window("09:00", "16:00", "16:50", 30)
    assert fitted.forced_close_time == "16:30"
    assert fitted.last_entry_time == "16:00"
    assert len(fitted.warnings) == 1
    message = fitted.warnings[0].message
    assert "forced_close_time" in message
    assert "16:50" in message
    assert "16:30" in message
    assert "30" in message
    assert fitted.warnings[0].code == "window_time_adjusted"


def test_misaligned_last_entry_rounds_down_with_warning():
    fitted = fit_window("09:00", "16:50", "18:00", 30)
    assert fitted.last_entry_time == "16:30"
    assert fitted.window_starts[-1] == "16:00"
    assert fitted.forced_close_time == "18:00"
    assert len(fitted.warnings) == 1
    message = fitted.warnings[0].message
    assert "last_entry_time" in message
    assert "16:50" in message
    assert "16:30" in message
    assert "30" in message


def test_both_misaligned_times_warn_with_field_names():
    fitted = fit_window("09:00", "16:50", "17:50", 30)
    assert fitted.last_entry_time == "16:30"
    assert fitted.forced_close_time == "17:30"
    assert len(fitted.warnings) == 2
    assert "last_entry_time" in fitted.warnings[0].message
    assert "forced_close_time" in fitted.warnings[1].message


def test_step_other_than_30_rounds_down():
    fitted = fit_window("09:00", "10:50", "11:10", 20)
    assert fitted.last_entry_time == "10:40"
    assert fitted.forced_close_time == "11:00"
    assert len(fitted.warnings) == 2
    assert "20" in fitted.warnings[0].message
    assert "10:50" in fitted.warnings[0].message
    assert "10:40" in fitted.warnings[0].message


def test_close_equal_to_last_entry_after_adjustment_is_accepted():
    fitted = fit_window("09:00", "16:30", "16:50", 30)
    assert fitted.forced_close_time == "16:30"
    assert fitted.forced_close_time == fitted.last_entry_time
    both = fit_window("09:00", "16:50", "16:50", 30)
    assert both.forced_close_time == "16:30"
    assert both.last_entry_time == "16:30"
    assert len(both.warnings) == 2


def test_no_possible_start_is_an_error_with_file_and_field():
    with pytest.raises(SlabError) as info:
        fit_window(
            "09:00",
            "09:20",
            "09:20",
            30,
            last_file="configs/defaults/instruments/win.json",
            close_file="configs/defaults/instruments/win.json",
        )
    error = info.value
    assert error.code == "config_invalid_value"
    assert error.file == "configs/defaults/instruments/win.json"
    assert error.field == "last_entry_time"
    assert error.message and error.hint


def test_forced_close_before_last_entry_is_refused():
    with pytest.raises(SlabError) as info:
        fit_window(
            "09:00",
            "10:30",
            "10:00",
            30,
            last_file="configs/instruments/win.json",
            close_file="configs/instruments/win.json",
        )
    error = info.value
    assert error.code == "config_invalid_value"
    assert error.file == "configs/instruments/win.json"
    assert error.field == "forced_close_time"
    assert error.message and error.hint


def test_forced_close_before_last_entry_on_same_step_is_refused():
    with pytest.raises(SlabError) as info:
        fit_window("09:00", "16:50", "16:40", 30)
    assert info.value.code == "config_invalid_value"
    assert info.value.field == "forced_close_time"


def test_window_starts_agree_with_prepare_grid():
    first = "09:00"
    last = "18:00"
    close = "18:00"
    step = 30
    starts = fit_window(first, last, close, step).window_starts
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
