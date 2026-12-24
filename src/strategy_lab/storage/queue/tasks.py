import json
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.models import (
    ALLOWED_TRANSITIONS,
    PENDING_REQUESTS,
    Task,
    now_iso,
)

COLUMNS = (
    "id, type, strategy, instrument, state, created_at, started_at, finished_at, "
    "pending_request, failure_code, failure_message, configuration_json, "
    "code_signature, holdout_cut, candle_signature, total_rounds, result_folder"
)
_UNSET = object()


def create_task(
    data_path: Path,
    task_type: str,
    strategy: str,
    instrument: str,
    *,
    configuration: Mapping[str, Any] | None = None,
    code_signature: str | None = None,
    holdout_cut: str | None = None,
    candle_signature: str | None = None,
    total_rounds: int | None = None,
    result_folder: str | None = None,
    created_at: str | None = None,
) -> Task:
    timestamp = created_at or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "INSERT INTO tasks ("
                "type, strategy, instrument, state, created_at, configuration_json, "
                "code_signature, holdout_cut, candle_signature, total_rounds, "
                "result_folder"
                ") VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?)",
                (
                    task_type,
                    strategy,
                    instrument,
                    timestamp,
                    _dump_configuration(configuration),
                    code_signature,
                    holdout_cut,
                    candle_signature,
                    total_rounds,
                    result_folder,
                ),
            )
            task_id = int(cursor.lastrowid)
            row = _select_task(transaction, task_id)
    return _row_to_task(row)


def update_task(
    data_path: Path,
    task_id: int,
    *,
    configuration: Mapping[str, Any] | None | object = _UNSET,
    code_signature: str | None | object = _UNSET,
    holdout_cut: str | None | object = _UNSET,
    candle_signature: str | None | object = _UNSET,
    total_rounds: int | None | object = _UNSET,
    result_folder: str | None | object = _UNSET,
) -> Task | None:
    assignments: list[str] = []
    values: list[Any] = []
    fields = (
        ("configuration_json", _dump_configuration(configuration), configuration),
        ("code_signature", code_signature, code_signature),
        ("holdout_cut", holdout_cut, holdout_cut),
        ("candle_signature", candle_signature, candle_signature),
        ("total_rounds", total_rounds, total_rounds),
        ("result_folder", result_folder, result_folder),
    )
    for column, stored, original in fields:
        if original is not _UNSET:
            assignments.append(f"{column} = ?")
            values.append(stored)
    if not assignments:
        return get_task(data_path, task_id)
    values.append(task_id)
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                f"UPDATE tasks SET {', '.join(assignments)} WHERE id = ?",
                values,
            )
            if cursor.rowcount == 0:
                return None
            row = _select_task(transaction, task_id)
    return _row_to_task(row)


def get_task(data_path: Path, task_id: int) -> Task | None:
    with open_database(data_path) as connection:
        row = _select_task(connection, task_id)
    return None if row is None else _row_to_task(row)


def list_tasks(data_path: Path) -> list[Task]:
    with open_database(data_path) as connection:
        rows = connection.execute(f"SELECT {COLUMNS} FROM tasks ORDER BY id").fetchall()
    return [_row_to_task(row) for row in rows]


def next_queued_task(data_path: Path) -> Task | None:
    with open_database(data_path) as connection:
        row = connection.execute(
            f"SELECT {COLUMNS} FROM tasks WHERE state = 'queued' ORDER BY id LIMIT 1"
        ).fetchone()
    return None if row is None else _row_to_task(row)


def change_state(
    data_path: Path,
    task_id: int,
    expected_state: str,
    new_state: str,
    *,
    failure_code: str | None = None,
    failure_message: str | None = None,
    now: str | None = None,
) -> bool:
    allowed = ALLOWED_TRANSITIONS.get(expected_state)
    if allowed is None or new_state not in allowed:
        raise ValueError(
            f"Transition from {expected_state!r} to {new_state!r} is not allowed"
        )
    timestamp = now or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "UPDATE tasks SET state = ?, "
                "started_at = CASE WHEN ? = 'running' AND started_at IS NULL "
                "THEN ? ELSE started_at END, "
                "finished_at = CASE WHEN ? IN ('done', 'failed', 'cancelled') "
                "THEN ? ELSE NULL END, "
                "failure_code = CASE WHEN ? = 'failed' THEN ? ELSE NULL END, "
                "failure_message = CASE WHEN ? = 'failed' THEN ? ELSE NULL END, "
                "pending_request = NULL "
                "WHERE id = ? AND state = ? "
                "AND (pending_request IS NULL OR pending_request != 'cancel' "
                "OR ? = 'cancelled')",
                (
                    new_state,
                    new_state,
                    timestamp,
                    new_state,
                    timestamp,
                    new_state,
                    failure_code,
                    new_state,
                    failure_message,
                    task_id,
                    expected_state,
                    new_state,
                ),
            )
            return cursor.rowcount == 1


def cancel_running_if_pending(
    data_path: Path,
    task_id: int,
    *,
    now: str | None = None,
) -> bool:
    timestamp = now or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "UPDATE tasks SET state = 'cancelled', finished_at = ?, "
                "failure_code = NULL, failure_message = NULL, pending_request = NULL "
                "WHERE id = ? AND state = 'running' AND pending_request = 'cancel' "
                "RETURNING id",
                (timestamp, task_id),
            )
            return cursor.fetchone() is not None


def request_task_action(
    data_path: Path,
    task_id: int,
    action: str,
) -> bool:
    if action not in PENDING_REQUESTS:
        raise ValueError(f"Unknown task request {action!r}")
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            if action == "pause":
                cursor = transaction.execute(
                    "UPDATE tasks SET pending_request = ? WHERE id = ? "
                    "AND state = 'running' "
                    "AND (pending_request IS NULL OR pending_request != 'cancel')",
                    (action, task_id),
                )
            else:
                cursor = transaction.execute(
                    "UPDATE tasks SET pending_request = ? WHERE id = ? "
                    "AND state = 'running'",
                    (action, task_id),
                )
            return cursor.rowcount > 0


def delete_task(data_path: Path, task_id: int) -> bool:
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cursor.rowcount > 0


def delete_task_unless_running(data_path: Path, task_id: int) -> str | None:
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "DELETE FROM tasks WHERE id = ? AND state != 'running' "
                "RETURNING id, result_folder",
                (task_id,),
            )
            row = cursor.fetchone()
            if row is not None:
                if isinstance(row[1], str) and row[1]:
                    transaction.execute(
                        "INSERT OR REPLACE INTO pending_task_folders "
                        "(task_id, result_folder) VALUES (?, ?)",
                        (task_id, row[1]),
                    )
                return "deleted"
            row = transaction.execute(
                "SELECT state FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            return None if row is None else str(row[0])


def pending_task_folders(data_path: Path) -> list[tuple[int, str | None]]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            "SELECT task_id, result_folder FROM pending_task_folders ORDER BY task_id"
        ).fetchall()
    return [(int(row[0]), row[1]) for row in rows]


def pending_folder_task_ids(data_path: Path) -> list[int]:
    return [task_id for task_id, _ in pending_task_folders(data_path)]


def clear_pending_folder_task(data_path: Path, task_id: int) -> bool:
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "DELETE FROM pending_task_folders WHERE task_id = ?", (task_id,)
            )
            return cursor.rowcount > 0


def _select_task(connection: sqlite3.Connection, task_id: int):
    return connection.execute(
        f"SELECT {COLUMNS} FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()


def _dump_configuration(configuration: object) -> str | None:
    if configuration is _UNSET:
        return None
    if configuration is None:
        return None
    return json.dumps(configuration, ensure_ascii=False, sort_keys=True)


def _row_to_task(row) -> Task:
    configuration = None if row[11] is None else json.loads(row[11])
    return Task(
        id=row[0],
        type=row[1],
        strategy=row[2],
        instrument=row[3],
        state=row[4],
        created_at=row[5],
        started_at=row[6],
        finished_at=row[7],
        pending_request=row[8],
        failure_code=row[9],
        failure_message=row[10],
        configuration=configuration,
        code_signature=row[12],
        holdout_cut=row[13],
        candle_signature=row[14],
        total_rounds=row[15],
        result_folder=row[16],
    )
