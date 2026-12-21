import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.platform.sqlite_version import check_sqlite_version

DATABASE_FILENAME = "slab.db"
SCHEMA_VERSION = 1
BUSY_TIMEOUT_MS = 30000
WAL_HINT = (
    "Use a local data folder that supports SQLite WAL, or update SQLite with `uv sync`."
)
SCHEMA_HINT = (
    "Use a version of the program that supports this database and do not delete it."
)
SCHEMA_SQL = """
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


@contextmanager
def open_database(data_path: Path) -> Iterator[sqlite3.Connection]:
    check_sqlite_version()
    connection = sqlite3.connect(
        data_path / DATABASE_FILENAME,
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,
    )
    try:
        mode = _enable_wal(connection)
        if mode != "wal":
            raise SlabError(
                "wal_unavailable",
                f"Database journal mode is {mode!r}, expected 'wal'",
                WAL_HINT,
            )
        _ensure_schema(connection)
        yield connection
    finally:
        connection.close()


def _enable_wal(connection: sqlite3.Connection) -> str:
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    row = connection.execute("PRAGMA journal_mode=WAL").fetchone()
    return str(row[0]).strip().lower() if row else ""


def _ensure_schema(connection: sqlite3.Connection) -> None:
    row = connection.execute("PRAGMA user_version").fetchone()
    version = int(row[0]) if row else 0
    if version > SCHEMA_VERSION:
        raise SlabError(
            "schema_unsupported",
            f"Database schema version {version} is newer than supported"
            f" version {SCHEMA_VERSION}",
            SCHEMA_HINT,
        )
    if version == 0:
        with write_transaction(connection) as transaction:
            transaction.execute(SCHEMA_SQL)
            transaction.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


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
