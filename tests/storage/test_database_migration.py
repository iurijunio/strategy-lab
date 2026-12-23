import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.storage import database

ROOT = Path(__file__).resolve().parents[2]
LEGACY_SQL = """
CREATE TABLE IF NOT EXISTS candle_files (
    instrument TEXT NOT NULL,
    month TEXT NOT NULL,
    version INTEGER NOT NULL,
    relative_path TEXT NOT NULL,
    candle_format_version INTEGER NOT NULL,
    signature TEXT NOT NULL,
    candle_count INTEGER NOT NULL,
    first_ts INTEGER NOT NULL,
    last_ts INTEGER NOT NULL,
    price_scale INTEGER NOT NULL,
    timezone TEXT NOT NULL,
    clock_offset_minutes INTEGER NOT NULL,
    origin TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    PRIMARY KEY (instrument, month)
)
"""
ROW = (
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


def make_v1(folder):
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "slab.db")
    try:
        connection.execute(LEGACY_SQL)
        connection.execute(
            "INSERT INTO candle_files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ROW,
        )
        connection.execute("PRAGMA user_version = 1")
        connection.commit()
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


def test_new_database_migrates_to_latest_version(tmp_path):
    with database.open_database(tmp_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert database.SCHEMA_VERSION == 2
    assert version == 2
    assert {
        "candle_files",
        "tasks",
        "rounds",
        "attempts",
        "task_candle_files",
    } <= tables


def test_v1_database_keeps_rows_and_matches_new_schema(tmp_path):
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    with database.open_database(fresh):
        pass
    old = tmp_path / "old"
    make_v1(old)
    with database.open_database(old) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        rows = connection.execute("SELECT * FROM candle_files").fetchall()
    assert version == database.SCHEMA_VERSION
    assert rows == [ROW]
    assert schema_rows(old) == schema_rows(fresh)


def test_failed_migration_leaves_v1_intact_and_usable(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    make_v1(folder)
    original = dict(database.MIGRATIONS)
    statements = original[database.SCHEMA_VERSION]
    monkeypatch.setattr(
        database,
        "MIGRATIONS",
        {
            **original,
            database.SCHEMA_VERSION: (*statements[:1], "CREATE TABLE broken ("),
        },
    )
    with pytest.raises(sqlite3.Error):
        with database.open_database(folder):
            pass
    connection = sqlite3.connect(folder / "slab.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("SELECT * FROM candle_files").fetchall() == [ROW]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        connection.close()
    assert "tasks" not in tables
    monkeypatch.setattr(database, "MIGRATIONS", original)
    with database.open_database(folder) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert connection.execute("SELECT * FROM candle_files").fetchall() == [ROW]


def test_killed_process_in_migration_leaves_v1_intact(tmp_path):
    folder = tmp_path / "data"
    make_v1(folder)
    script = (
        "import os, pathlib, sqlite3, sys\n"
        "from strategy_lab.storage import database\n"
        "real_connect = sqlite3.connect\n"
        "def connect(*args, **kwargs):\n"
        "    connection = real_connect(*args, **kwargs)\n"
        "    def trace(sql):\n"
        "        if 'CREATE TABLE rounds' in sql:\n"
        "            os._exit(7)\n"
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
    assert result.returncode == 7
    assert result.stderr == ""
    connection = sqlite3.connect(folder / "slab.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("SELECT * FROM candle_files").fetchall() == [ROW]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        connection.close()
    assert "tasks" not in tables
    assert "rounds" not in tables
    with database.open_database(folder) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert connection.execute("SELECT * FROM candle_files").fetchall() == [ROW]


def test_two_processes_open_v1_at_once(tmp_path):
    folder = tmp_path / "data"
    make_v1(folder)
    ready_one = tmp_path / "ready1"
    ready_two = tmp_path / "ready2"
    go = tmp_path / "go"
    script = (
        "import pathlib, sys, time\n"
        "from strategy_lab.storage import database\n"
        "path, ready, go = map(pathlib.Path, sys.argv[1:4])\n"
        "ready.write_text('x')\n"
        "while not go.exists():\n"
        "    time.sleep(0.01)\n"
        "with database.open_database(path) as connection:\n"
        "    version = connection.execute('PRAGMA user_version').fetchone()[0]\n"
        "    rows = connection.execute('SELECT COUNT(*) FROM candle_files').fetchone()[0]\n"
        "print(version, rows, database.SCHEMA_VERSION)\n"
    )
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(folder), str(ready), str(go)],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for ready in (ready_one, ready_two)
    ]
    deadline = time.monotonic() + 30
    while not (ready_one.exists() and ready_two.exists()):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    go.write_text("x")
    outputs = []
    for process in processes:
        out, err = process.communicate(timeout=60)
        assert process.returncode == 0, err
        outputs.append(out.strip())
    assert sorted(outputs) == ["2 1 2", "2 1 2"]
    connection = sqlite3.connect(folder / "slab.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert connection.execute("SELECT * FROM candle_files").fetchall() == [ROW]
    finally:
        connection.close()


def test_newer_schema_still_refused(tmp_path):
    connection = sqlite3.connect(tmp_path / "slab.db")
    try:
        connection.execute(f"PRAGMA user_version = {database.SCHEMA_VERSION + 1}")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(SlabError) as exc_info:
        with database.open_database(tmp_path):
            pass
    assert exc_info.value.code == "schema_unsupported"
