import json

import pytest

from line_support import (
    hand_month,
    make_candle_day,
    make_task_project,
    start_done_round,
    write_line_round,
    line_settings_for,
)

from strategy_lab.jobs.manage.line import compute_line


def build_hand(tmp_path, monkeypatch):
    feb = make_candle_day(
        "2025-02-10",
        [(540, 100, 100, 100, 100)],
    )
    root, data_path, task, folder, round_item, job = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb)],
    )
    start_done_round(data_path, task, round_item)
    lines = write_line_round(
        folder,
        round_item,
        (1,),
        [
            {
                "genes": (0, 0, 0, 0),
                "start": 540,
                "end": 570,
                "close": 570,
                "weekday_mask": 1,
                "trades": 3,
                "net": 1.0,
                "drawdown": 2.0,
                "fr": 0.5,
                "weekday_trades": [3],
                "weekday_net": [1.0],
            }
        ],
        {
            "near_copy_max_steps": job.search.near_copy_max_steps,
            "good_region_min_trades": job.search.good_region_min_trades,
            "good_region_min_fr": job.search.good_region_min_fr,
            "good_marker_min_members": job.search.good_marker_min_members,
            "seed_min_fr": job.search.seed_min_fr,
        },
    )
    assert len(lines) == 1
    return root, task, "1-0"


def test_hand_checked_trades_equity_and_check(tmp_path, monkeypatch):
    root, task, line_id = build_hand(tmp_path, monkeypatch)
    result = compute_line(root, task.id, line_id)
    assert result["line"]["round"] == 1
    assert result["line"]["round_key"] == (
        "M1:long:points:stop_multiple:no_signal_exit"
    )
    assert result["line"]["parameters"] == {"level": 100}
    assert result["line"]["stop"] == 2
    assert result["line"]["target"] == 1.0
    assert result["line"]["window"] == {
        "start": "09:00",
        "end": "09:30",
        "close": "09:30",
    }
    assert result["line"]["weekdays"] == ["mon"]
    assert result["line"]["trades"] == 3
    assert result["line"]["net"] == 1.0
    assert result["line"]["drawdown"] == 2.0
    assert result["line"]["best_fr"] == 0.5
    assert result["line"]["members"] == 1
    assert result["line"]["good_marker"] is False
    assert result["line"]["to_scan"] is True
    assert result["line"]["reason"] is None
    assert result["check"] == {
        "result": "equal",
        "code_changed": False,
        "stored": {"trades": 3, "net": 1.0, "drawdown": 2.0, "best_fr": 0.5},
        "recomputed": {"trades": 3, "net": 1.0, "drawdown": 2.0, "best_fr": 0.5},
    }
    assert result["trades"] == [
        {
            "number": 1,
            "side": "long",
            "entry_time": "2025-01-06T09:01:00",
            "exit_time": "2025-01-06T09:02:00",
            "entry_price": 100.0,
            "exit_price": 102.0,
            "stop_price": 98.0,
            "target_price": 102.0,
            "exit_reason": "target",
            "ambiguous": False,
            "gross": 2.0,
            "costs": 0.0,
            "net": 2.0,
            "mae": -1.0,
            "mfe": 3.0,
        },
        {
            "number": 2,
            "side": "long",
            "entry_time": "2025-01-06T09:04:00",
            "exit_time": "2025-01-06T09:04:00",
            "entry_price": 100.0,
            "exit_price": 98.0,
            "stop_price": 98.0,
            "target_price": 102.0,
            "exit_reason": "stop",
            "ambiguous": False,
            "gross": -2.0,
            "costs": 0.0,
            "net": -2.0,
            "mae": -3.0,
            "mfe": 1.0,
        },
        {
            "number": 3,
            "side": "long",
            "entry_time": "2025-01-06T09:06:00",
            "exit_time": "2025-01-06T09:30:00",
            "entry_price": 100.0,
            "exit_price": 101.0,
            "stop_price": 98.0,
            "target_price": 102.0,
            "exit_reason": "close_time",
            "ambiguous": False,
            "gross": 1.0,
            "costs": 0.0,
            "net": 1.0,
            "mae": -1.0,
            "mfe": 1.0,
        },
    ]
    assert result["equity"] == [
        {"time": "2025-01-06T09:02:00", "net_total": 2.0, "drawdown": 0.0},
        {"time": "2025-01-06T09:04:00", "net_total": 0.0, "drawdown": 2.0},
        {"time": "2025-01-06T09:30:00", "net_total": 1.0, "drawdown": 1.0},
    ]
    json.dumps(result, allow_nan=False)
