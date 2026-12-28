import hashlib
import sqlite3

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.storage import database
from strategy_lab.storage.database import open_database
from strategy_lab.storage.queue.candle_files import pin_candle_files
from strategy_lab.storage.queue.models import CandleFileRef
from strategy_lab.storage.queue.rounds import start_round
from strategy_lab.storage.queue.tasks import create_task

ROUND_KEY = "M1:long:points:stop_multiple:opposite_signal"


def make_file():
    return CandleFileRef(
        "alpha",
        "2026-11",
        1,
        "candles/alpha/2026-11/v1.parquet",
        "sig1",
        1,
        5,
        1000,
        5000,
        100,
        "America/Sao_Paulo",
        -180,
    )


def test_damaged_file_is_refused_without_touching_it(tmp_path):
    path = tmp_path / "slab.db"
    original = b"this is not a sqlite database"
    path.write_bytes(original)
    with pytest.raises(SlabError) as exc_info:
        with open_database(tmp_path):
            pass
    assert exc_info.value.code == "schema_invalid"
    assert exc_info.value.hint
    assert path.read_bytes() == original


def test_negative_user_version_is_refused(tmp_path):
    path = tmp_path / "slab.db"
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA user_version = -1")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(SlabError) as exc_info:
        with open_database(tmp_path):
            pass
    assert exc_info.value.code == "schema_invalid"
    assert exc_info.value.hint
    connection = sqlite3.connect(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == -1
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
            == []
        )
    finally:
        connection.close()


def make_negative(path):
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA user_version = -1")
        connection.commit()
    finally:
        connection.close()


def make_newer(path):
    connection = sqlite3.connect(path)
    try:
        connection.execute(f"PRAGMA user_version = {database.SCHEMA_VERSION + 1}")
        connection.commit()
    finally:
        connection.close()


def make_v1_missing(path):
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA user_version = 1")
        connection.commit()
    finally:
        connection.close()


def make_v2_missing(path):
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE candle_files (instrument TEXT)")
        connection.execute("PRAGMA user_version = 2")
        connection.commit()
    finally:
        connection.close()


def make_damaged(path):
    path.write_bytes(b"this is not a sqlite database")


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        (make_negative, "schema_invalid"),
        (make_newer, "schema_unsupported"),
        (make_v1_missing, "schema_invalid"),
        (make_v2_missing, "schema_invalid"),
        (make_damaged, "schema_invalid"),
    ],
)
def test_refused_database_stays_byte_identical(tmp_path, setup, code):
    path = tmp_path / "slab.db"
    setup(path)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(SlabError) as exc_info:
        with open_database(tmp_path):
            pass
    assert exc_info.value.code == code
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert sorted(item.name for item in tmp_path.iterdir()) == ["slab.db"]


def test_missing_table_for_claimed_version_is_refused(tmp_path):
    path = tmp_path / "slab.db"
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE candle_files (instrument TEXT)")
        connection.execute("PRAGMA user_version = 2")
        connection.commit()
    finally:
        connection.close()
    before = (
        sqlite3.connect(path)
        .execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
        .fetchall()
    )
    with pytest.raises(SlabError) as exc_info:
        with open_database(tmp_path):
            pass
    assert exc_info.value.code == "schema_invalid"
    assert exc_info.value.hint
    assert "tasks" in exc_info.value.message
    connection = sqlite3.connect(path)
    try:
        after = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
        assert after == before
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
    finally:
        connection.close()


def test_version_one_without_candle_table_is_refused(tmp_path):
    path = tmp_path / "slab.db"
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA user_version = 1")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(SlabError) as exc_info:
        with open_database(tmp_path):
            pass
    assert exc_info.value.code == "schema_invalid"
    assert "candle_files" in exc_info.value.message


def test_task_state_check_is_enforced(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    with open_database(tmp_path) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE tasks SET state = 'bogus' WHERE id = ?", (task.id,)
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE tasks SET pending_request = 'bogus' WHERE id = ?",
                (task.id,),
            )
        assert (
            connection.execute(
                "SELECT state FROM tasks WHERE id = ?", (task.id,)
            ).fetchone()[0]
            == "queued"
        )


def test_foreign_keys_cascade_and_reject_orphans(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    pin_candle_files(tmp_path, task.id, [make_file()])
    with open_database(tmp_path) as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO rounds (task_id, round_number, round_key, state) "
                "VALUES (999, 1, 'key', 'running')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO task_candle_files ("
                "task_id, instrument, month, version, relative_path, signature, "
                "candle_format_version, candle_count, first_ts, last_ts, "
                "price_scale, timezone, clock_offset_minutes"
                ") VALUES (999, 'alpha', '2026-11', 1, 'path', 'sig', "
                "1, 0, 0, 0, 1, 'UTC', 0)"
            )
        connection.execute("DELETE FROM tasks WHERE id = ?", (task.id,))
        assert connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM rounds").fetchone()[0] == 0
        assert (
            connection.execute("SELECT COUNT(*) FROM task_candle_files").fetchone()[0]
            == 0
        )


def test_migrations_apply_in_order(tmp_path, monkeypatch):
    migrations = {
        1: (
            "CREATE TABLE order_log (step INTEGER)",
            "INSERT INTO order_log VALUES (1)",
        ),
        2: ("INSERT INTO order_log VALUES (2)",),
        3: ("INSERT INTO order_log VALUES (3)",),
        4: ("INSERT INTO order_log VALUES (4)",),
        5: ("INSERT INTO order_log VALUES (5)",),
    }
    monkeypatch.setattr(database, "MIGRATIONS", migrations)
    with database.open_database(tmp_path) as connection:
        rows = connection.execute("SELECT step FROM order_log").fetchall()
    assert rows == [(1,), (2,), (3,), (4,), (5,)]
