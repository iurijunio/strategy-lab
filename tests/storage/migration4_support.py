import sqlite3
from pathlib import Path

from strategy_lab.storage import database

NEW_COLUMNS = ("request_json", "click_configuration_json", "run_requested")
TASKS = (
    (
        1,
        "queued",
        None,
        None,
        "2026-12-23T10:00:00+00:00",
        None,
        None,
        None,
        None,
        None,
        None,
        182,
        None,
    ),
    (
        2,
        "running",
        None,
        "2026-12-23T11:00:00+00:00",
        "2026-12-23T10:00:00+00:00",
        None,
        None,
        None,
        '{"search": {"directions": ["long"]}}',
        "code123",
        "2026-06-18T00:00:00",
        182,
        "searches/alpha/channel_breakout/0002_2026-12-23",
    ),
    (
        3,
        "paused",
        "pause",
        "2026-12-23T12:00:00+00:00",
        "2026-12-23T10:00:00+00:00",
        None,
        None,
        None,
        '{"search": {"directions": ["long"]}}',
        "code123",
        "2026-06-18T00:00:00",
        182,
        "searches/alpha/channel_breakout/0003_2026-12-23",
    ),
    (
        4,
        "done",
        None,
        "2026-12-23T13:00:00+00:00",
        "2026-12-23T10:00:00+00:00",
        "2026-12-23T13:00:00+00:00",
        None,
        None,
        '{"search": {"directions": ["long"]}}',
        "code123",
        "2026-06-18T00:00:00",
        182,
        "searches/alpha/channel_breakout/0004_2026-12-23",
    ),
    (
        5,
        "failed",
        None,
        "2026-12-23T14:00:00+00:00",
        "2026-12-23T10:00:00+00:00",
        "2026-12-23T14:00:00+00:00",
        "source_invalid",
        "Stored candles use different settings.",
        None,
        "code123",
        None,
        182,
        None,
    ),
    (
        6,
        "cancelled",
        None,
        "2026-12-23T15:00:00+00:00",
        "2026-12-23T10:00:00+00:00",
        "2026-12-23T15:00:00+00:00",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ),
)
CANDLE_ROW = (
    "alpha",
    "2026-11",
    2,
    "candles/alpha/2026-11/v2.parquet",
    1,
    "abc123",
    42,
    1000,
    2000,
    1,
    "UTC",
    0,
    "source/alpha",
    "2026-11-30T10:00:00+00:00",
)
PIN_ROW = (
    4,
    "alpha",
    "2026-11",
    2,
    "candles/alpha/2026-11/v2.parquet",
    "abc123",
    1,
    42,
    1000,
    2000,
    1,
    "UTC",
    0,
)
OLD_TASK_COLUMNS = (
    "id, type, strategy, instrument, state, created_at, started_at, finished_at, "
    "pending_request, failure_code, failure_message, configuration_json, "
    "code_signature, holdout_cut, candle_signature, total_rounds, result_folder"
)


def make_v3(folder):
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "slab.db")
    try:
        for target in (1, 2, 3):
            for statement in database.MIGRATIONS[target]:
                connection.execute(statement)
        connection.execute(
            "INSERT INTO candle_files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            CANDLE_ROW,
        )
        for row in TASKS:
            connection.execute(
                "INSERT INTO tasks (id, type, strategy, instrument, state, "
                "pending_request, started_at, created_at, finished_at, "
                "failure_code, failure_message, configuration_json, "
                "code_signature, holdout_cut, total_rounds, result_folder) "
                "VALUES (?, 'search', 'channel_breakout', 'alpha', ?, ?, ?, ?, "
                "?, ?, ?, ?, ?, ?, ?, ?)",
                row,
            )
        connection.execute(
            "INSERT INTO rounds (task_id, round_number, round_key, state, "
            "started_at, finished_at, end_reason, tests, elapsed_seconds) "
            "VALUES (4, 1, 'M1:long:points:stop_multiple:no_signal_exit', "
            "'done', '2026-12-23T10:00:01+00:00', '2026-12-23T10:01:00+00:00', "
            "'limit', 50, 59.0)"
        )
        connection.execute(
            "INSERT INTO attempts (strategy, instrument, attempt_date, task_id, "
            "round_number, type, tests, regions_evaluated, "
            "tests_without_acceptable_region, sharpe_count) "
            "VALUES ('channel_breakout', 'alpha', '2026-12-23', 4, 1, "
            "'search', 50, 30, 50, 0)"
        )
        connection.execute(
            "INSERT INTO pending_task_folders (task_id, result_folder) "
            "VALUES (9, 'searches/alpha/channel_breakout/0009_2026-12-23')"
        )
        connection.execute(
            "INSERT INTO task_candle_files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            PIN_ROW,
        )
        connection.execute("PRAGMA user_version = 3")
        connection.commit()
    finally:
        connection.close()


def original_rows(folder):
    connection = sqlite3.connect(folder / "slab.db")
    try:
        return {
            "candle_files": connection.execute(
                "SELECT * FROM candle_files ORDER BY instrument, month"
            ).fetchall(),
            "tasks": connection.execute(
                f"SELECT {OLD_TASK_COLUMNS} FROM tasks ORDER BY id"
            ).fetchall(),
            "rounds": connection.execute(
                "SELECT * FROM rounds ORDER BY task_id, round_number"
            ).fetchall(),
            "attempts": connection.execute(
                "SELECT * FROM attempts ORDER BY id"
            ).fetchall(),
            "pending_task_folders": connection.execute(
                "SELECT * FROM pending_task_folders ORDER BY task_id"
            ).fetchall(),
            "task_candle_files": connection.execute(
                "SELECT * FROM task_candle_files ORDER BY task_id, instrument, month"
            ).fetchall(),
        }
    finally:
        connection.close()


def schema_rows(folder):
    connection = sqlite3.connect(folder / "slab.db")
    try:
        tables = sorted(
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        )
        return {
            table: (
                connection.execute(f"PRAGMA table_info({table})").fetchall(),
                connection.execute(f"PRAGMA foreign_key_list({table})").fetchall(),
                sorted(
                    connection.execute(f"PRAGMA index_list({table})").fetchall(),
                    key=lambda row: row[1],
                ),
            )
            for table in tables
        }
    finally:
        connection.close()


def task_columns(folder):
    connection = sqlite3.connect(folder / "slab.db")
    try:
        return [
            row[1] for row in connection.execute("PRAGMA table_info(tasks)").fetchall()
        ]
    finally:
        connection.close()
