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
from strategy_lab.storage.queue.run_requested import (
    mark_queued_run_requested,
    unmark_queued_run_requested,
)
from strategy_lab.storage.queue.family_joins import ensure_waiting_joins
from strategy_lab.storage.queue.task_rows import (
    COLUMNS,
    UNSET,
    dump_configuration,
    dump_json,
    row_to_task,
)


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
    request: Mapping[str, Any] | None = None,
    click_configuration: Mapping[str, Any] | None = None,
    run_requested: bool = False,
    created_at: str | None = None,
) -> Task:
    timestamp = created_at or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "INSERT INTO tasks ("
                "type, strategy, instrument, state, created_at, configuration_json, "
                "code_signature, holdout_cut, candle_signature, total_rounds, "
                "result_folder, request_json, click_configuration_json, "
                "run_requested"
                ") VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task_type,
                    strategy,
                    instrument,
                    timestamp,
                    dump_configuration(configuration),
                    code_signature,
                    holdout_cut,
                    candle_signature,
                    total_rounds,
                    result_folder,
                    dump_json(request),
                    dump_json(click_configuration),
                    int(bool(run_requested)),
                ),
            )
            task_id = int(cursor.lastrowid)
            row = _select_task(transaction, task_id)
    return row_to_task(row)


def update_task(
    data_path: Path,
    task_id: int,
    *,
    configuration: Mapping[str, Any] | None | object = UNSET,
    code_signature: str | None | object = UNSET,
    holdout_cut: str | None | object = UNSET,
    candle_signature: str | None | object = UNSET,
    total_rounds: int | None | object = UNSET,
    result_folder: str | None | object = UNSET,
    family_timeframes: tuple[str, ...] | list[str] | None | object = UNSET,
) -> Task | None:
    assignments: list[str] = []
    values: list[Any] = []
    fields = (
        ("configuration_json", dump_configuration(configuration), configuration),
        ("code_signature", code_signature, code_signature),
        ("holdout_cut", holdout_cut, holdout_cut),
        ("candle_signature", candle_signature, candle_signature),
        ("total_rounds", total_rounds, total_rounds),
        ("result_folder", result_folder, result_folder),
    )
    for column, stored, original in fields:
        if original is not UNSET:
            assignments.append(f"{column} = ?")
            values.append(stored)
    if not assignments and family_timeframes is UNSET:
        return get_task(data_path, task_id)
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            if assignments:
                cursor = transaction.execute(
                    f"UPDATE tasks SET {', '.join(assignments)} WHERE id = ?",
                    [*values, task_id],
                )
                if cursor.rowcount == 0:
                    return None
            row = _select_task(transaction, task_id)
            if row is None:
                return None
            if family_timeframes is not UNSET and family_timeframes is not None:
                ensure_waiting_joins(
                    transaction,
                    task_id,
                    family_timeframes,
                    now_iso(),
                )
    return row_to_task(row)


def get_task(data_path: Path, task_id: int) -> Task | None:
    with open_database(data_path) as connection:
        row = _select_task(connection, task_id)
    return None if row is None else row_to_task(row)


def list_tasks(data_path: Path) -> list[Task]:
    with open_database(data_path) as connection:
        rows = connection.execute(f"SELECT {COLUMNS} FROM tasks ORDER BY id").fetchall()
    return [row_to_task(row) for row in rows]


def next_queued_task(data_path: Path) -> Task | None:
    with open_database(data_path) as connection:
        row = connection.execute(
            f"SELECT {COLUMNS} FROM tasks WHERE state = 'queued' ORDER BY id LIMIT 1"
        ).fetchone()
    return None if row is None else row_to_task(row)


def requeue_running(
    data_path: Path, task_id: int, *, now: str | None = None
) -> str | None:
    timestamp = now or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            row = transaction.execute(
                "UPDATE tasks SET "
                "state = CASE "
                "WHEN pending_request = 'cancel' THEN 'cancelled' "
                "WHEN pending_request = 'pause' THEN 'paused' "
                "ELSE 'queued' END, "
                "finished_at = CASE WHEN pending_request = 'cancel' THEN ? ELSE NULL END, "
                "failure_code = NULL, failure_message = NULL, pending_request = NULL "
                "WHERE id = ? AND state = 'running' "
                "RETURNING state",
                (timestamp, task_id),
            ).fetchone()
    return None if row is None else str(row[0])


def change_state(
    data_path: Path,
    task_id: int,
    expected_state: str,
    new_state: str,
    *,
    failure_code: str | None = None,
    failure_message: str | None = None,
    run_requested: bool | None = None,
    now: str | None = None,
) -> bool:
    allowed = ALLOWED_TRANSITIONS.get(expected_state)
    if allowed is None or new_state not in allowed:
        raise ValueError(
            f"Transition from {expected_state!r} to {new_state!r} is not allowed"
        )
    timestamp = now or now_iso()
    requested = None if run_requested is None else int(bool(run_requested))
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
                "pending_request = NULL, "
                "run_requested = COALESCE(?, run_requested) "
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
                    requested,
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
                "AND NOT EXISTS (SELECT 1 FROM family_joins "
                "WHERE task_id = ? AND state = 'running') "
                "RETURNING id, result_folder",
                (task_id, task_id),
            )
            row = cursor.fetchone()
            if row is not None:
                transaction.execute(
                    "DELETE FROM family_joins WHERE task_id = ?", (task_id,)
                )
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
            if row is None:
                return None
            join_row = transaction.execute(
                "SELECT 1 FROM family_joins WHERE task_id = ? "
                "AND state = 'running' LIMIT 1",
                (task_id,),
            ).fetchone()
            if join_row is not None:
                return "join_running"
            return str(row[0])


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
