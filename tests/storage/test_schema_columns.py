import hashlib
import sqlite3

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.storage import database
from strategy_lab.storage.database import open_database
from strategy_lab.storage.queue.tasks import create_task


def make_missing_column(path, table, column):
    connection = sqlite3.connect(path)
    try:
        for version in sorted(database.MIGRATIONS):
            for statement in database.MIGRATIONS[version]:
                connection.execute(statement)
        connection.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        connection.execute(f"PRAGMA user_version = {database.SCHEMA_VERSION}")
        connection.commit()
    finally:
        connection.close()


@pytest.mark.parametrize(
    ("table", "column"),
    [
        ("task_candle_files", "price_scale"),
        ("task_candle_files", "clock_offset_minutes"),
        ("candle_files", "signature"),
        ("tasks", "holdout_cut"),
        ("tasks", "request_json"),
        ("tasks", "click_configuration_json"),
        ("tasks", "run_requested"),
    ],
)
def test_schema_version_missing_column_is_refused_without_changing_file(
    tmp_path, table, column
):
    path = tmp_path / "slab.db"
    make_missing_column(path, table, column)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(SlabError) as exc_info:
        with open_database(tmp_path):
            pass
    assert exc_info.value.code == "schema_invalid"
    assert column in exc_info.value.message
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


NEW_COLUMNS = (
    "candle_format_version",
    "candle_count",
    "first_ts",
    "last_ts",
    "price_scale",
    "timezone",
    "clock_offset_minutes",
)


@pytest.mark.parametrize("column", NEW_COLUMNS)
def test_task_candle_file_metadata_columns_reject_null(tmp_path, column):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    row = {
        "task_id": task.id,
        "instrument": "alpha",
        "month": "2026-11",
        "version": 1,
        "relative_path": "candles/alpha/2026-11/v1.parquet",
        "signature": "sig1",
        "candle_format_version": 1,
        "candle_count": 5,
        "first_ts": 1000,
        "last_ts": 5000,
        "price_scale": 100,
        "timezone": "UTC",
        "clock_offset_minutes": 0,
    }
    row[column] = None
    names = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    with open_database(tmp_path) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                f"INSERT INTO task_candle_files ({names}) VALUES ({marks})",
                tuple(row.values()),
            )
