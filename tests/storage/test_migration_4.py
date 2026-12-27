import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from migration4_support import (
    NEW_COLUMNS,
    TASKS,
    make_v3,
    original_rows,
    schema_rows,
    task_columns,
)

from strategy_lab.storage import database
from strategy_lab.storage.queue.tasks import get_task

ROOT = Path(__file__).resolve().parents[2]
V3_TASK_COLUMNS = [
    "id",
    "type",
    "strategy",
    "instrument",
    "state",
    "created_at",
    "started_at",
    "finished_at",
    "pending_request",
    "failure_code",
    "failure_message",
    "configuration_json",
    "code_signature",
    "holdout_cut",
    "candle_signature",
    "total_rounds",
    "result_folder",
]


def test_v3_database_migrates_to_4_keeping_every_row_and_defaults(tmp_path):
    folder = tmp_path / "migrated"
    make_v3(folder)
    before = original_rows(folder)
    with database.open_database(folder) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        new_rows = connection.execute(
            "SELECT id, request_json, click_configuration_json, run_requested "
            "FROM tasks ORDER BY id"
        ).fetchall()
    assert version == 4
    assert database.SCHEMA_VERSION == 4
    assert original_rows(folder) == before
    assert new_rows == [(row[0], None, None, 0) for row in TASKS]
    task = get_task(folder, 4)
    assert task.request is None
    assert task.click_configuration is None
    assert task.run_requested is False


def test_migrated_v3_and_new_database_have_the_same_schema(tmp_path):
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    with database.open_database(fresh):
        pass
    old = tmp_path / "old"
    make_v3(old)
    with database.open_database(old):
        pass
    assert schema_rows(old) == schema_rows(fresh)
    columns = task_columns(old)
    assert all(column in columns for column in NEW_COLUMNS)


def test_migrated_v3_enforces_run_requested_check(tmp_path):
    folder = tmp_path / "migrated"
    make_v3(folder)
    with database.open_database(folder) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE tasks SET run_requested = 2 WHERE id = 1")
        row = connection.execute(
            "SELECT run_requested FROM tasks WHERE id = 1"
        ).fetchone()
    assert row == (0,)


def test_failed_migration_4_rolls_back_whole_v3(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    make_v3(folder)
    before = original_rows(folder)
    original = {key: tuple(value) for key, value in database.MIGRATIONS.items()}
    statements = original[4]
    monkeypatch.setattr(
        database,
        "MIGRATIONS",
        {**original, 4: (*statements[:1], "CREATE TABLE broken (")},
    )
    with pytest.raises(sqlite3.Error):
        with database.open_database(folder):
            pass
    connection = sqlite3.connect(folder / "slab.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        connection.close()
    assert "broken" not in tables
    assert "request_json" not in task_columns(folder)
    assert original_rows(folder) == before
    monkeypatch.setattr(database, "MIGRATIONS", original)
    with database.open_database(folder) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 4
    assert original_rows(folder) == before


def test_killed_process_during_migration_4_rolls_back_whole_v3(tmp_path):
    folder = tmp_path / "data"
    make_v3(folder)
    before = original_rows(folder)
    script = (
        "import os, pathlib, sqlite3, sys\n"
        "from strategy_lab.storage import database\n"
        "real_connect = sqlite3.connect\n"
        "def connect(*args, **kwargs):\n"
        "    connection = real_connect(*args, **kwargs)\n"
        "    def trace(sql):\n"
        "        if 'ALTER TABLE tasks ADD COLUMN request_json' in sql:\n"
        "            os._exit(9)\n"
        "    connection.set_trace_callback(trace)\n"
        "    return connection\n"
        "sqlite3.connect = connect\n"
        "with database.open_database(pathlib.Path(sys.argv[1])):\n"
        "    pass\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script, str(folder)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 9
    assert result.stderr == ""
    assert task_columns(folder) == V3_TASK_COLUMNS
    connection = sqlite3.connect(folder / "slab.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
    finally:
        connection.close()
    assert original_rows(folder) == before
    with database.open_database(folder) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 4
    assert original_rows(folder) == before
