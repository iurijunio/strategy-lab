import json

import pytest

from line_support import (
    feb_candle,
    hand_month,
    make_candle_day,
    make_single_line,
    make_task_project_for_hand,
    rewrite_metadata,
    stored_row,
)

from results_support import rewrite_parquet
from strategy_lab.jobs.manage.line import compute_line
from strategy_lab.jobs.manage.results import search_lines
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.storage.queue.tasks import update_task


def test_short_percent_stop_and_negative_lines(tmp_path, monkeypatch):
    rows = [
        (540, 200, 200, 200, 200),
        (541, 200, 201, 199, 200),
        (542, 200, 203, 200, 201),
    ]
    root, _, task, _, _, _ = make_single_line(
        tmp_path,
        monkeypatch,
        [("2025-01", make_candle_day("2025-01-06", rows)), ("2025-02", feb_candle())],
        stored_row(),
        search_data={
            "directions": ["short"],
            "stop_types": ["percent"],
            "stop_percent": {"from": 1.0, "to": 1.0, "step": 1.0},
        },
    )
    result = compute_line(root, task.id, "1-0")
    assert result["line"]["round_key"] == (
        "M1:short:percent:stop_multiple:no_signal_exit"
    )
    assert result["line"]["stop"] == 1.0
    assert result["trades"] == [
        {
            "number": 1,
            "side": "short",
            "entry_time": "2025-01-06T09:01:00",
            "exit_time": "2025-01-06T09:02:00",
            "entry_price": 200.0,
            "exit_price": 202.0,
            "stop_price": 202.0,
            "target_price": 198.0,
            "exit_reason": "stop",
            "ambiguous": False,
            "gross": -2.0,
            "costs": 0.0,
            "net": -2.0,
            "mae": -3.0,
            "mfe": 1.0,
        }
    ]
    assert result["equity"] == [
        {"time": "2025-01-06T09:02:00", "net_total": -2.0, "drawdown": 2.0}
    ]
    assert result["check"]["result"] == "different"
    assert result["check"]["recomputed"] == {
        "trades": 1,
        "net": -2.0,
        "drawdown": 2.0,
        "best_fr": -1.0,
    }
    json.dumps(result, allow_nan=False)


def test_signal_exits_both_sides(tmp_path, monkeypatch):
    rows = [
        (540, 100, 100, 100, 100),
        (541, 100, 100, 100, 100),
        (542, 150, 200, 150, 200),
        (543, 200, 200, 200, 200),
        (544, 200, 200, 200, 200),
        (545, 200, 200, 100, 100),
        (546, 100, 100, 100, 101),
    ]
    root, _, task, _, _, _ = make_single_line(
        tmp_path,
        monkeypatch,
        [("2025-01", make_candle_day("2025-01-06", rows)), ("2025-02", feb_candle())],
        stored_row(),
        strategy_data={"exit_modes": ["opposite_signal"]},
        search_data={
            "directions": ["both"],
            "stop_types": ["points"],
            "target_multiple": {"from": 3.0, "to": 3.0, "step": 1.0},
        },
        sheet_data={"stop_points": {"default": {"from": 50, "to": 50, "step": 1}}},
    )
    result = compute_line(root, task.id, "1-0")
    assert result["line"]["round_key"] == (
        "M1:both:points:stop_multiple:opposite_signal"
    )
    assert [trade["side"] for trade in result["trades"]] == ["long", "short"]
    assert [trade["exit_reason"] for trade in result["trades"]] == [
        "signal",
        "signal",
    ]
    assert result["trades"][0]["entry_time"] == "2025-01-06T09:01:00"
    assert result["trades"][0]["exit_time"] == "2025-01-06T09:03:00"
    assert result["trades"][0]["entry_price"] == 100.0
    assert result["trades"][0]["exit_price"] == 200.0
    assert result["trades"][0]["stop_price"] == 50.0
    assert result["trades"][0]["target_price"] == 250.0
    assert result["trades"][0]["gross"] == 100.0
    assert result["trades"][0]["mae"] == 0.0
    assert result["trades"][0]["mfe"] == 100.0
    assert result["trades"][1]["entry_time"] == "2025-01-06T09:04:00"
    assert result["trades"][1]["exit_time"] == "2025-01-06T09:06:00"
    assert result["trades"][1]["entry_price"] == 200.0
    assert result["trades"][1]["exit_price"] == 100.0
    assert result["trades"][1]["stop_price"] == 250.0
    assert result["trades"][1]["target_price"] == 50.0
    assert result["trades"][1]["mfe"] == 100.0
    assert result["equity"][-1] == {
        "time": "2025-01-06T09:06:00",
        "net_total": 200.0,
        "drawdown": 0.0,
    }


def test_ambiguous_stop_and_target_in_one_bar(tmp_path, monkeypatch):
    rows = [
        (540, 100, 100, 100, 100),
        (541, 100, 100, 100, 100),
        (542, 100, 103, 97, 100),
    ]
    root, _, task, _, _, _ = make_single_line(
        tmp_path,
        monkeypatch,
        [("2025-01", make_candle_day("2025-01-06", rows)), ("2025-02", feb_candle())],
        stored_row(),
    )
    result = compute_line(root, task.id, "1-0")
    trade = result["trades"][0]
    assert trade["exit_reason"] == "stop"
    assert trade["ambiguous"] is True
    assert trade["entry_time"] == "2025-01-06T09:01:00"
    assert trade["exit_time"] == "2025-01-06T09:02:00"
    assert trade["entry_price"] == 100.0
    assert trade["exit_price"] == 98.0
    assert trade["stop_price"] == 98.0
    assert trade["target_price"] == 102.0


def test_tampered_stored_number_is_different_and_keeps_trades(tmp_path, monkeypatch):
    root, data_path, task, folder, round_item, _ = make_task_project_for_hand(
        tmp_path, monkeypatch
    )
    lines_path = round_paths(folder, round_item.key)[1]
    rewrite_parquet(
        lines_path,
        "SELECT * REPLACE (CAST(best_fr + 1.0 AS DOUBLE) AS best_fr) "
        "FROM read_parquet(?)",
        [str(lines_path)],
    )
    result = compute_line(root, task.id, "1-0")
    assert result["check"]["result"] == "different"
    assert result["check"]["stored"]["best_fr"] == 1.5
    assert result["check"]["recomputed"]["best_fr"] == 0.5
    assert result["line"]["best_fr"] == 1.5
    assert len(result["trades"]) == 3
    assert result["equity"][-1]["net_total"] == 1.0


def test_code_changed_compares_task_signature(tmp_path, monkeypatch):
    root, data_path, task, _, _, _ = make_task_project_for_hand(tmp_path, monkeypatch)
    update_task(data_path, task.id, code_signature="old-code")
    result = compute_line(root, task.id, "1-0")
    assert result["check"]["result"] == "equal"
    assert result["check"]["code_changed"] is True


def test_data_after_cut_is_never_read(tmp_path, monkeypatch):
    root, data_path, task, _, _, _ = make_task_project_for_hand(tmp_path, monkeypatch)
    before = compute_line(root, task.id, "1-0")
    feb = data_path / "candles" / "alpha" / "2025-02" / "v1.parquet"
    feb.write_bytes(b"not a parquet file")
    after = compute_line(root, task.id, "1-0")
    assert after == before


def test_opened_line_equals_the_listed_line(tmp_path, monkeypatch):
    root, _, task, _, _, _ = make_task_project_for_hand(tmp_path, monkeypatch)
    listed = search_lines(root, task.id)["lines"]
    assert listed == [compute_line(root, task.id, "1-0")["line"]]
