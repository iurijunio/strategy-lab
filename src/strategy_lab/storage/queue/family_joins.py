import math
from pathlib import Path

from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.errors import task_not_found
from strategy_lab.storage.queue.models import FamilyJoin, now_iso

COLUMNS = (
    "task_id, timeframe, state, min_equal_trades, line_count, family_count, "
    "updated_at, failure_code, failure_message"
)


def _row_to_join(row) -> FamilyJoin:
    return FamilyJoin(
        task_id=int(row[0]),
        timeframe=str(row[1]),
        state=str(row[2]),
        min_equal_trades=row[3],
        line_count=row[4],
        family_count=row[5],
        updated_at=row[6],
        failure_code=row[7],
        failure_message=row[8],
    )


def _validate_limit(value) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or not 0 < float(value) <= 1
    ):
        raise ValueError("min_equal_trades must be above 0 and at most 1")
    return float(value)


def ensure_waiting_joins(transaction, task_id: int, timeframes, timestamp: str) -> None:
    for timeframe in timeframes:
        transaction.execute(
            "INSERT OR IGNORE INTO family_joins "
            "(task_id, timeframe, state, updated_at) VALUES (?, ?, 'waiting', ?)",
            (task_id, timeframe, timestamp),
        )


def enqueue_timeframe_join(
    transaction,
    task_id: int,
    timeframe: str,
    min_equal_trades: float,
    timestamp: str,
) -> int:
    cursor = transaction.execute(
        "UPDATE family_joins SET state = 'queued', min_equal_trades = ?, "
        "line_count = NULL, family_count = NULL, failure_code = NULL, "
        "failure_message = NULL, updated_at = ? "
        "WHERE task_id = ? AND timeframe = ? AND state = 'waiting'",
        (min_equal_trades, timestamp, task_id, timeframe),
    )
    return cursor.rowcount


def list_family_joins(data_path: Path, task_id: int) -> list[FamilyJoin]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            f"SELECT {COLUMNS} FROM family_joins WHERE task_id = ? ORDER BY rowid",
            (task_id,),
        ).fetchall()
    return [_row_to_join(row) for row in rows]


def next_queued_join(data_path: Path) -> FamilyJoin | None:
    with open_database(data_path) as connection:
        row = connection.execute(
            f"SELECT {COLUMNS} FROM family_joins WHERE state = 'queued' "
            "ORDER BY task_id, timeframe LIMIT 1"
        ).fetchone()
    return None if row is None else _row_to_join(row)


def claim_join(
    data_path: Path,
    task_id: int,
    timeframe: str,
    *,
    now: str | None = None,
) -> FamilyJoin | None:
    timestamp = now or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "UPDATE family_joins SET state = 'running', updated_at = ? "
                "WHERE task_id = ? AND timeframe = ? AND state = 'queued'",
                (timestamp, task_id, timeframe),
            )
            if cursor.rowcount != 1:
                return None
            row = transaction.execute(
                f"SELECT {COLUMNS} FROM family_joins "
                "WHERE task_id = ? AND timeframe = ?",
                (task_id, timeframe),
            ).fetchone()
    return _row_to_join(row)


def mark_join_ready(
    data_path: Path,
    task_id: int,
    timeframe: str,
    *,
    line_count: int,
    family_count: int,
    min_equal_trades: float | None = None,
    now: str | None = None,
) -> bool:
    timestamp = now or now_iso()
    limit = None if min_equal_trades is None else _validate_limit(min_equal_trades)
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "UPDATE family_joins SET state = 'ready', line_count = ?, "
                "family_count = ?, "
                "min_equal_trades = COALESCE(?, min_equal_trades), "
                "failure_code = NULL, failure_message = NULL, updated_at = ? "
                "WHERE task_id = ? AND timeframe = ? AND state = 'running'",
                (
                    int(line_count),
                    int(family_count),
                    limit,
                    timestamp,
                    task_id,
                    timeframe,
                ),
            )
            return cursor.rowcount == 1


def mark_join_failed(
    data_path: Path,
    task_id: int,
    timeframe: str,
    failure_code: str,
    failure_message: str,
    *,
    now: str | None = None,
) -> bool:
    timestamp = now or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "UPDATE family_joins SET state = 'failed', line_count = NULL, "
                "family_count = NULL, failure_code = ?, failure_message = ?, "
                "updated_at = ? WHERE task_id = ? AND timeframe = ? "
                "AND state IN ('queued', 'running')",
                (
                    failure_code,
                    failure_message,
                    timestamp,
                    task_id,
                    timeframe,
                ),
            )
            return cursor.rowcount == 1


def fail_running_joins(
    data_path: Path,
    failure_code: str,
    failure_message: str,
    *,
    now: str | None = None,
) -> list[FamilyJoin]:
    timestamp = now or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            rows = transaction.execute(
                f"SELECT {COLUMNS} FROM family_joins WHERE state = 'running' "
                "ORDER BY task_id, timeframe"
            ).fetchall()
            if rows:
                transaction.execute(
                    "UPDATE family_joins SET state = 'failed', line_count = NULL, "
                    "family_count = NULL, failure_code = ?, failure_message = ?, "
                    "updated_at = ? WHERE state = 'running'",
                    (failure_code, failure_message, timestamp),
                )
    return [_row_to_join(row) for row in rows]


def fail_queued_joins(
    data_path: Path,
    failure_code: str,
    failure_message: str,
    *,
    now: str | None = None,
) -> int:
    timestamp = now or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "UPDATE family_joins SET state = 'failed', line_count = NULL, "
                "family_count = NULL, failure_code = ?, failure_message = ?, "
                "updated_at = ? WHERE state = 'queued'",
                (failure_code, failure_message, timestamp),
            )
            return cursor.rowcount


def requeue_family_joins(
    data_path: Path,
    task_id: int,
    timeframes,
    *,
    min_equal_trades: float,
    now: str | None = None,
) -> str:
    timestamp = now or now_iso()
    limit = _validate_limit(min_equal_trades)
    chosen = list(timeframes)
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            row = transaction.execute(
                "SELECT state FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise task_not_found(task_id)
            state = str(row[0])
            if state in ("queued", "running"):
                return state
            active = transaction.execute(
                "SELECT state FROM family_joins WHERE task_id = ? "
                "AND state IN ('queued', 'running') ORDER BY rowid LIMIT 1",
                (task_id,),
            ).fetchone()
            if active is not None:
                return f"join_{active[0]}"
            for timeframe in chosen:
                transaction.execute(
                    "INSERT INTO family_joins (task_id, timeframe, state, "
                    "min_equal_trades, updated_at) VALUES (?, ?, 'queued', ?, ?) "
                    "ON CONFLICT (task_id, timeframe) DO UPDATE SET "
                    "state = 'queued', min_equal_trades = excluded.min_equal_trades, "
                    "line_count = NULL, family_count = NULL, failure_code = NULL, "
                    "failure_message = NULL, updated_at = excluded.updated_at",
                    (task_id, timeframe, limit, timestamp),
                )
            return "queued"
