import sqlite3

import pytest

from strategy_lab.jobs.manage.families import family_items
from strategy_lab.storage import database
from strategy_lab.storage.queue.tasks import get_task

TASK_SQL = (
    "INSERT INTO tasks (id, type, strategy, instrument, state, created_at, "
    "configuration_json, total_rounds, result_folder) VALUES (?, 'search', "
    "'channel_breakout', 'alpha', ?, '2026-12-23T10:00:00+00:00', ?, 1, ?)"
)
CONFIGURATION = (
    '{"instrument": {"timeframes": ["M5"]}, "search": {"family_min_equal_trades": 0.7}}'
)


def make_v4(folder):
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "slab.db")
    try:
        for target in (1, 2, 3, 4):
            for statement in database.MIGRATIONS[target]:
                connection.execute(statement)
        connection.execute(
            TASK_SQL,
            (
                1,
                "done",
                CONFIGURATION,
                "searches/alpha/channel_breakout/0001_2026-12-23",
            ),
        )
        connection.execute(
            TASK_SQL,
            (
                2,
                "failed",
                CONFIGURATION,
                "searches/alpha/channel_breakout/0002_2026-12-23",
            ),
        )
        connection.execute(
            "INSERT INTO rounds (task_id, round_number, round_key, state, tests) "
            "VALUES (1, 1, 'M5:long:points:stop_multiple:no_signal_exit', "
            "'done', 10)"
        )
        connection.execute(
            "INSERT INTO attempts (strategy, instrument, attempt_date, task_id, "
            "round_number, type, tests, regions_evaluated, "
            "tests_without_acceptable_region, sharpe_count) "
            "VALUES ('channel_breakout', 'alpha', '2026-12-23', 1, 1, 'search', "
            "10, 5, 10, 0)"
        )
        connection.execute("PRAGMA user_version = 4")
        connection.commit()
    finally:
        connection.close()


def rows(folder):
    connection = sqlite3.connect(folder / "slab.db")
    try:
        return {
            "tasks": connection.execute(
                "SELECT id, state, configuration_json, result_folder "
                "FROM tasks ORDER BY id"
            ).fetchall(),
            "rounds": connection.execute(
                "SELECT task_id, round_number, round_key, state, tests "
                "FROM rounds ORDER BY task_id, round_number"
            ).fetchall(),
            "attempts": connection.execute(
                "SELECT task_id, round_number, tests FROM attempts"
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


def test_v4_database_migrates_to_5_and_existing_searches_read_missing(tmp_path):
    folder = tmp_path / "data"
    make_v4(folder)
    before = rows(folder)
    with database.open_database(folder) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        joins = connection.execute("SELECT COUNT(*) FROM family_joins").fetchone()[0]
    assert database.SCHEMA_VERSION == 5
    assert version == 5
    assert joins == 0
    assert rows(folder) == before
    task = get_task(folder, 1)
    assert task is not None
    assert family_items(folder, task) == [
        {
            "timeframe": "M5",
            "state": "missing",
            "count": None,
            "min_equal_trades": None,
            "failure_code": None,
            "failure_message": None,
        }
    ]
    assert family_items(folder, get_task(folder, 2))[0]["state"] == "missing"


def test_migrated_v4_and_new_database_have_the_same_schema(tmp_path):
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    with database.open_database(fresh):
        pass
    old = tmp_path / "old"
    make_v4(old)
    with database.open_database(old):
        pass
    assert schema_rows(old) == schema_rows(fresh)


def test_failed_migration_5_rolls_back_v4(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    make_v4(folder)
    before = rows(folder)
    original = {key: tuple(value) for key, value in database.MIGRATIONS.items()}
    statements = original[5]
    monkeypatch.setattr(
        database,
        "MIGRATIONS",
        {**original, 5: (*statements, "CREATE TABLE broken (")},
    )
    with pytest.raises(sqlite3.Error):
        with database.open_database(folder):
            pass
    connection = sqlite3.connect(folder / "slab.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 4
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        connection.close()
    assert "family_joins" not in tables
    assert rows(folder) == before
    monkeypatch.setattr(database, "MIGRATIONS", original)
    with database.open_database(folder) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 5
    assert rows(folder) == before
