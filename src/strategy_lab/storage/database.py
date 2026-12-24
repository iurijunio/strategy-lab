import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.platform.sqlite_version import check_sqlite_version
from strategy_lab.storage.schema import MIGRATIONS

DATABASE_FILENAME = "slab.db"
SCHEMA_VERSION = max(MIGRATIONS)
BUSY_TIMEOUT_MS = 30000
WAL_RETRY_SECONDS = 0.01
WAL_HINT = (
    "Use a local data folder that supports SQLite WAL, or update SQLite with `uv sync`."
)
WAL_LOCK_HINT = "Close other programs using the data folder and try again."
SCHEMA_HINT = (
    "Use a version of the program that supports this database and do not delete it."
)
SCHEMA_INVALID_HINT = (
    "Restore the database from a backup or move the damaged file aside and import"
    " the candles again."
)


@contextmanager
def open_database(data_path: Path) -> Iterator[sqlite3.Connection]:
    check_sqlite_version()
    connection = sqlite3.connect(
        data_path / DATABASE_FILENAME,
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,
    )
    try:
        deadline = time.monotonic() + BUSY_TIMEOUT_MS / 1000
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            version = _initial_version(connection, deadline)
            mode = _enable_wal(connection, deadline)
            if mode != "wal":
                raise SlabError(
                    "wal_unavailable",
                    f"Database journal mode is {mode!r}, expected 'wal'",
                    WAL_HINT,
                )
            connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        except sqlite3.DatabaseError:
            raise _invalid_database("Database file is unreadable or damaged.") from None
        _ensure_schema(connection, version)
        yield connection
    finally:
        connection.close()


def _arm_attempt(connection: sqlite3.Connection, deadline: float, action: str) -> None:
    remaining = (deadline - time.monotonic()) * 1000
    if remaining <= 0:
        raise SlabError(
            "wal_unavailable",
            f"Database stayed locked for {BUSY_TIMEOUT_MS} ms while {action}",
            WAL_LOCK_HINT,
        )
    connection.execute(f"PRAGMA busy_timeout = {int(remaining)}")


def _initial_version(connection: sqlite3.Connection, deadline: float) -> int:
    while True:
        _arm_attempt(connection, deadline, "reading the schema")
        try:
            return _validated_version(connection)
        except sqlite3.OperationalError as exc:
            if not _is_locked(exc):
                raise
            time.sleep(WAL_RETRY_SECONDS)


def _enable_wal(connection: sqlite3.Connection, deadline: float) -> str:
    while True:
        _arm_attempt(connection, deadline, "enabling WAL")
        try:
            current = _journal_mode(connection)
            if current == "wal":
                return current
            row = connection.execute("PRAGMA journal_mode=WAL").fetchone()
            return str(row[0]).strip().lower() if row else ""
        except sqlite3.OperationalError as exc:
            if not _is_locked(exc):
                raise
            time.sleep(WAL_RETRY_SECONDS)


def _journal_mode(connection: sqlite3.Connection) -> str:
    row = connection.execute("PRAGMA journal_mode").fetchone()
    return str(row[0]).strip().lower() if row else ""


def _is_locked(error: sqlite3.OperationalError) -> bool:
    code = getattr(error, "sqlite_errorcode", None)
    if code is not None and (code & 0xFF) in (
        sqlite3.SQLITE_BUSY,
        sqlite3.SQLITE_LOCKED,
    ):
        return True
    text = str(error).lower()
    return "locked" in text or "busy" in text


def _ensure_schema(connection: sqlite3.Connection, version: int) -> None:
    if version == SCHEMA_VERSION:
        return
    with write_transaction(connection) as transaction:
        version = _validated_version(transaction)
        if version == SCHEMA_VERSION:
            return
        for target in range(version + 1, SCHEMA_VERSION + 1):
            for statement in MIGRATIONS[target]:
                transaction.execute(statement)
        transaction.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _validated_version(connection: sqlite3.Connection) -> int:
    version = _schema_version(connection)
    if version < 0:
        raise _invalid_database(f"Database schema version {version} is negative")
    if version > SCHEMA_VERSION:
        raise _unsupported(version)
    if version > 0:
        existing = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        expected = _expected_schema(version)
        for table in expected:
            if table not in existing:
                raise _invalid_database(
                    f"Database schema version {version} is missing table '{table}'"
                )
        for table, columns in expected.items():
            actual = {
                row[1] for row in connection.execute(f"PRAGMA table_info({table})")
            }
            for column in columns:
                if column not in actual:
                    raise _invalid_database(
                        f"Database schema version {version} table '{table}'"
                        f" is missing column '{column}'"
                    )
    return version


@lru_cache(maxsize=None)
def _expected_from_statements(
    statements: tuple[str, ...],
) -> dict[str, tuple[str, ...]]:
    connection = sqlite3.connect(":memory:")
    try:
        for statement in statements:
            connection.execute(statement)
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {
            table: tuple(
                row[1] for row in connection.execute(f"PRAGMA table_info({table})")
            )
            for table in tables
        }
    finally:
        connection.close()


def _expected_schema(version: int) -> dict[str, tuple[str, ...]]:
    statements = tuple(
        statement
        for target in range(1, version + 1)
        for statement in MIGRATIONS.get(target, ())
    )
    return _expected_from_statements(statements)


def _schema_version(connection: sqlite3.Connection) -> int:
    row = connection.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row else 0


def _unsupported(version: int) -> SlabError:
    return SlabError(
        "schema_unsupported",
        f"Database schema version {version} is newer than supported"
        f" version {SCHEMA_VERSION}",
        SCHEMA_HINT,
    )


def _invalid_database(reason: str) -> SlabError:
    return SlabError("schema_invalid", reason, SCHEMA_INVALID_HINT)


@contextmanager
def write_transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
