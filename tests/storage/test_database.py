import sqlite3
import time

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.platform.sqlite_version import check_sqlite_version
from strategy_lab.storage import database


def test_opens_database_in_wal_with_schema(tmp_path):
    with database.open_database(tmp_path) as connection:
        mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        assert str(mode).strip().lower() == "wal"
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        assert version == database.SCHEMA_VERSION
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "candle_files" in tables
    assert (tmp_path / "slab.db").is_file()


def test_reopening_keeps_data_and_schema(tmp_path):
    with database.open_database(tmp_path) as connection:
        connection.execute("CREATE TABLE notes (value TEXT)")
        connection.execute("INSERT INTO notes VALUES ('kept')")
    with database.open_database(tmp_path) as connection:
        rows = connection.execute("SELECT value FROM notes").fetchall()
        assert rows == [("kept",)]
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        assert version == database.SCHEMA_VERSION


def capture_connections(monkeypatch):
    captured = []
    original = database.sqlite3.connect

    def connect(*args, **kwargs):
        connection = original(*args, **kwargs)
        captured.append(connection)
        return connection

    monkeypatch.setattr(database.sqlite3, "connect", connect)
    return captured


def assert_closed(connection):
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")


def test_connection_closed_on_success(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    captured = capture_connections(monkeypatch)
    with database.open_database(folder) as connection:
        connection.execute("SELECT 1").fetchone()
    assert captured == [connection]
    assert_closed(connection)


def test_connection_closed_on_body_failure(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    captured = capture_connections(monkeypatch)
    with pytest.raises(RuntimeError):
        with database.open_database(folder) as connection:
            raise RuntimeError("boom")
    assert captured == [connection]
    assert_closed(connection)


def test_connection_closed_on_wal_failure(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setattr(database, "_enable_wal", lambda connection, deadline: "delete")
    captured = capture_connections(monkeypatch)
    with pytest.raises(SlabError) as exc_info:
        with database.open_database(folder):
            pass
    assert exc_info.value.code == "wal_unavailable"
    assert len(captured) == 1
    assert_closed(captured[0])


def test_wal_failure_names_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "_enable_wal", lambda connection, deadline: "delete")
    with pytest.raises(SlabError) as exc_info:
        with database.open_database(tmp_path):
            pass
    assert exc_info.value.code == "wal_unavailable"
    assert "delete" in exc_info.value.message


def test_too_old_sqlite_refused_before_file_created(tmp_path, monkeypatch):
    def refuse():
        check_sqlite_version((3, 40, 0))

    monkeypatch.setattr(database, "check_sqlite_version", refuse)
    with pytest.raises(SlabError) as exc_info:
        with database.open_database(tmp_path):
            pass
    assert exc_info.value.code == "sqlite_unsupported"
    assert list(tmp_path.iterdir()) == []


def test_newer_schema_refused(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    connection = sqlite3.connect(folder / "slab.db")
    try:
        connection.execute(f"PRAGMA user_version = {database.SCHEMA_VERSION + 1}")
        connection.commit()
    finally:
        connection.close()
    captured = capture_connections(monkeypatch)
    with pytest.raises(SlabError) as exc_info:
        with database.open_database(folder):
            pass
    assert exc_info.value.code == "schema_unsupported"
    assert len(captured) == 1
    assert_closed(captured[0])


def test_existing_empty_database_gets_schema(tmp_path):
    connection = sqlite3.connect(tmp_path / "slab.db")
    connection.close()
    with database.open_database(tmp_path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        assert version == database.SCHEMA_VERSION


def test_open_restores_full_busy_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "BUSY_TIMEOUT_MS", 1234)
    with database.open_database(tmp_path) as connection:
        timeout = connection.execute("PRAGMA busy_timeout").fetchone()[0]
    assert timeout == 1234


def test_non_locked_operational_error_is_not_retried(tmp_path, monkeypatch):
    def fail(connection):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(database, "_validated_version", fail)
    monkeypatch.setattr(database, "BUSY_TIMEOUT_MS", 500)
    started = time.monotonic()
    with pytest.raises(SlabError) as exc_info:
        with database.open_database(tmp_path):
            pass
    elapsed = time.monotonic() - started
    assert exc_info.value.code == "schema_invalid"
    assert elapsed < 0.4


def test_write_transaction_commits(tmp_path):
    with database.open_database(tmp_path) as connection:
        connection.execute("CREATE TABLE notes (value TEXT)")
        with database.write_transaction(connection) as transaction:
            transaction.execute("INSERT INTO notes VALUES ('saved')")
    with database.open_database(tmp_path) as connection:
        rows = connection.execute("SELECT value FROM notes").fetchall()
        assert rows == [("saved",)]


def test_write_transaction_rolls_back(tmp_path):
    with database.open_database(tmp_path) as connection:
        connection.execute("CREATE TABLE notes (value TEXT)")
        with pytest.raises(RuntimeError):
            with database.write_transaction(connection) as transaction:
                transaction.execute("INSERT INTO notes VALUES ('lost')")
                raise RuntimeError("boom")
        assert connection.in_transaction is False
        rows = connection.execute("SELECT value FROM notes").fetchall()
        assert rows == []
