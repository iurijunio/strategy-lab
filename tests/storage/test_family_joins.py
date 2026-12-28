import sqlite3
import subprocess
import sys
from pathlib import Path

from family_join_support import ROUND_KEY, make_summary, prepared_task

from strategy_lab.storage.queue.family_joins import list_family_joins
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import create_task, update_task

ROOT = Path(__file__).resolve().parents[2]


def test_update_task_creates_waiting_join_per_timeframe(tmp_path):
    task = create_task(tmp_path, "search", "channel_breakout", "alpha")
    updated = update_task(
        tmp_path,
        task.id,
        family_timeframes=("M5", "M1", "M5"),
    )
    assert updated is not None
    rows = list_family_joins(tmp_path, task.id)
    assert [(row.timeframe, row.state) for row in rows] == [
        ("M5", "waiting"),
        ("M1", "waiting"),
    ]
    assert all(
        row.min_equal_trades is None
        and row.line_count is None
        and row.family_count is None
        and row.failure_code is None
        and row.failure_message is None
        for row in rows
    )


def test_task_without_joins_has_no_rows(tmp_path):
    task = create_task(tmp_path, "search", "channel_breakout", "alpha")
    assert list_family_joins(tmp_path, task.id) == []


def test_last_round_queues_join_in_same_transaction(tmp_path):
    task = prepared_task(tmp_path)
    update_task(tmp_path, task.id, family_timeframes=("M1",))
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-01-10",
        join_timeframe="M1",
    )
    row = list_family_joins(tmp_path, task.id)[0]
    assert row.state == "queued"
    assert row.min_equal_trades == 0.7
    assert row.updated_at is not None
    assert row.failure_code is None


def test_round_without_last_flag_leaves_join_waiting(tmp_path):
    task = prepared_task(tmp_path)
    update_task(tmp_path, task.id, family_timeframes=("M1",))
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-01-10",
    )
    row = list_family_joins(tmp_path, task.id)[0]
    assert row.state == "waiting"


def test_join_not_queued_for_task_without_join_row(tmp_path):
    task = prepared_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-01-10",
        join_timeframe="M1",
    )
    assert list_family_joins(tmp_path, task.id) == []


def test_crash_between_round_update_and_join_update_rolls_back_both(tmp_path):
    task = prepared_task(tmp_path)
    update_task(tmp_path, task.id, family_timeframes=("M1",))
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    script = (
        "import os, sqlite3, sys\n"
        "from pathlib import Path\n"
        "from strategy_lab.storage.queue.rounds import record_round_result\n"
        "real_connect = sqlite3.connect\n"
        "def connect(*args, **kwargs):\n"
        "    connection = real_connect(*args, **kwargs)\n"
        "    def trace(sql):\n"
        "        if 'UPDATE family_joins' in sql:\n"
        "            os._exit(9)\n"
        "    connection.set_trace_callback(trace)\n"
        "    return connection\n"
        "sqlite3.connect = connect\n"
        "summary = {\n"
        "    'round_key': sys.argv[2], 'end_reason': 'limit', 'tests': 10,\n"
        "    'discarded_tests': 0, 'tests_with_good_region': 1,\n"
        "    'good_region_count': 1, 'stored_region_count': 1, 'lines': 1,\n"
        "    'lines_to_scan': 1, 'elapsed_seconds': 0.0, 'last_find_test': None,\n"
        "    'regions_evaluated': 1, 'tests_without_acceptable_region': 0,\n"
        "    'sharpe_count': 0, 'sharpe_mean': None, 'sharpe_variance': None,\n"
        "    'sharpe_best': None, 'find_count': 0,\n"
        "}\n"
        "record_round_result(\n"
        "    Path(sys.argv[1]), int(sys.argv[3]), 1, summary,\n"
        "    attempt_date='2026-01-10', join_timeframe='M1',\n"
        ")\n"
    )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            str(tmp_path),
            ROUND_KEY,
            str(task.id),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 9
    assert result.stderr == ""
    connection = sqlite3.connect(tmp_path / "slab.db")
    try:
        rounds = connection.execute(
            "SELECT state, finished_at FROM rounds WHERE task_id = ?",
            (task.id,),
        ).fetchall()
        attempts = connection.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
        joins = connection.execute(
            "SELECT state, min_equal_trades FROM family_joins "
            "WHERE task_id = ? AND timeframe = 'M1'",
            (task.id,),
        ).fetchall()
    finally:
        connection.close()
    assert rounds == [("running", None)]
    assert attempts == 0
    assert joins == [("waiting", None)]
    record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-01-10",
        join_timeframe="M1",
    )
    row = list_family_joins(tmp_path, task.id)[0]
    assert row.state == "queued"
    assert row.min_equal_trades == 0.7


def test_join_limit_comes_from_pinned_configuration_when_omitted(tmp_path):
    task = create_task(tmp_path, "search", "channel_breakout", "alpha")
    update_task(
        tmp_path,
        task.id,
        configuration={"search": {"family_min_equal_trades": 0.85}},
        family_timeframes=("M1",),
    )
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-01-10",
        join_timeframe="M1",
    )
    assert list_family_joins(tmp_path, task.id)[0].min_equal_trades == 0.85
