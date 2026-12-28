from collections.abc import Mapping
import json
import math
from pathlib import Path
from typing import Any

from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.attempts import write_attempt
from strategy_lab.storage.queue.errors import require_task, task_not_found
from strategy_lab.storage.queue.family_joins import enqueue_timeframe_join
from strategy_lab.storage.queue.models import Round, now_iso
from strategy_lab.storage.queue.summary import (
    MISSING,
    SUMMARY_COLUMNS,
    validate_attempt_date,
    validate_progress_value,
    validate_summary,
)

COLUMNS = (
    "task_id, round_number, round_key, state, started_at, finished_at, "
    + ", ".join(SUMMARY_COLUMNS)
)
CLEARS = ", ".join(f"{column} = NULL" for column in SUMMARY_COLUMNS)
UPDATES = ", ".join(f"{column} = ?" for column in SUMMARY_COLUMNS)


def start_round(
    data_path: Path,
    task_id: int,
    round_number: int,
    round_key: str,
    *,
    started_at: str | None = None,
) -> Round:
    timestamp = started_at or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            require_task(transaction, task_id)
            row = transaction.execute(
                "SELECT state, round_key FROM rounds "
                "WHERE task_id = ? AND round_number = ?",
                (task_id, round_number),
            ).fetchone()
            if row is None:
                transaction.execute(
                    "INSERT INTO rounds ("
                    "task_id, round_number, round_key, state, started_at, finished_at"
                    ") VALUES (?, ?, ?, 'running', ?, NULL)",
                    (task_id, round_number, round_key, timestamp),
                )
            else:
                state, existing_key = row
                if state != "running":
                    raise ValueError(
                        f"Round {round_number} of task {task_id} is already finished"
                    )
                if existing_key != round_key:
                    raise ValueError(
                        f"Invalid value for 'round_key': round {round_number}"
                        f" of task {task_id} has {existing_key!r}"
                    )
                transaction.execute(
                    f"UPDATE rounds SET state = 'running', finished_at = NULL, "
                    f"{CLEARS} WHERE task_id = ? AND round_number = ?",
                    (task_id, round_number),
                )
            row = _select_round(transaction, task_id, round_number)
    return _row_to_round(row)


def update_round_progress(
    data_path: Path,
    task_id: int,
    round_number: int,
    *,
    tests: int,
    find_count: int,
) -> bool:
    tests_value = validate_progress_value("tests", tests)
    find_value = validate_progress_value("find_count", find_count)
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            require_task(transaction, task_id)
            cursor = transaction.execute(
                "UPDATE rounds SET tests = ?, find_count = ? "
                "WHERE task_id = ? AND round_number = ? AND state = 'running' "
                "AND (tests IS NULL OR tests <= ?) "
                "AND (find_count IS NULL OR find_count <= ?)",
                (
                    tests_value,
                    find_value,
                    task_id,
                    round_number,
                    tests_value,
                    find_value,
                ),
            )
            if cursor.rowcount == 1:
                return True
            row = transaction.execute(
                "SELECT state, tests, find_count FROM rounds "
                "WHERE task_id = ? AND round_number = ?",
                (task_id, round_number),
            ).fetchone()
            if row is None or row[0] != "running":
                return False
            if row[1] is not None and tests_value < row[1]:
                raise ValueError(
                    f"Invalid value for 'tests': {tests_value} is less than {row[1]}"
                )
            raise ValueError(
                f"Invalid value for 'find_count': {find_value} is less than {row[2]}"
            )


def _family_limit(configuration_json, supplied) -> float:
    value = supplied
    if value is None:
        value = 0.7
        if isinstance(configuration_json, str):
            try:
                configuration = json.loads(configuration_json)
            except (ValueError, RecursionError):
                configuration = None
            if isinstance(configuration, Mapping):
                search = configuration.get("search")
                if isinstance(search, Mapping) and "family_min_equal_trades" in search:
                    value = search["family_min_equal_trades"]
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or not 0 < float(value) <= 1
    ):
        raise ValueError("Invalid value for 'family_min_equal_trades'")
    return float(value)


def record_round_result(
    data_path: Path,
    task_id: int,
    round_number: int,
    summary: Mapping[str, Any],
    *,
    attempt_date: str,
    finished_at: str | None = None,
    join_timeframe: str | None = None,
    min_equal_trades: float | None = None,
) -> Round:
    round_key, values = validate_summary(summary)
    date_value = validate_attempt_date(attempt_date)
    timestamp = finished_at or now_iso()
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            task_row = transaction.execute(
                "SELECT strategy, instrument, type, configuration_json "
                "FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            if task_row is None:
                raise task_not_found(task_id)
            row = transaction.execute(
                "SELECT state, round_key, tests, find_count FROM rounds "
                "WHERE task_id = ? AND round_number = ?",
                (task_id, round_number),
            ).fetchone()
            if row is None:
                raise ValueError(
                    f"Round {round_number} of task {task_id} does not exist"
                )
            state, existing_key, progress_tests, progress_finds = row
            if state != "running":
                raise ValueError(
                    f"Round {round_number} of task {task_id} is not running"
                )
            if existing_key != round_key:
                raise ValueError(
                    f"Invalid value for 'round_key': round {round_number}"
                    f" of task {task_id} has {existing_key!r}"
                )
            if values["find_count"] is MISSING:
                values["find_count"] = progress_finds
            if progress_tests is not None and values["tests"] < progress_tests:
                raise ValueError(
                    f"Invalid value for 'tests': {values['tests']}"
                    f" is less than {progress_tests}"
                )
            if (
                progress_finds is not None
                and values["find_count"] is not None
                and values["find_count"] < progress_finds
            ):
                raise ValueError(
                    f"Invalid value for 'find_count': {values['find_count']}"
                    f" is less than {progress_finds}"
                )
            transaction.execute(
                "UPDATE rounds SET state = 'done', finished_at = ?, "
                f"{UPDATES} WHERE task_id = ? AND round_number = ?",
                (
                    timestamp,
                    *(values[column] for column in SUMMARY_COLUMNS),
                    task_id,
                    round_number,
                ),
            )
            write_attempt(
                transaction,
                strategy=task_row[0],
                instrument=task_row[1],
                attempt_date=date_value,
                task_id=task_id,
                round_number=round_number,
                task_type=task_row[2],
                tests=values["tests"],
                regions_evaluated=values["regions_evaluated"],
                tests_without_acceptable_region=values[
                    "tests_without_acceptable_region"
                ],
                sharpe_count=values["sharpe_count"],
                sharpe_mean=values["sharpe_mean"],
                sharpe_variance=values["sharpe_variance"],
                sharpe_best=values["sharpe_best"],
            )
            if join_timeframe is not None:
                limit = _family_limit(task_row[3], min_equal_trades)
                enqueue_timeframe_join(
                    transaction,
                    task_id,
                    join_timeframe,
                    limit,
                    timestamp,
                )
            row = _select_round(transaction, task_id, round_number)
    return _row_to_round(row)


def list_rounds(data_path: Path, task_id: int) -> list[Round]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            f"SELECT {COLUMNS} FROM rounds WHERE task_id = ? ORDER BY round_number",
            (task_id,),
        ).fetchall()
    return [_row_to_round(row) for row in rows]


def list_rounds_by_task(data_path: Path) -> dict[int, list[Round]]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            f"SELECT {COLUMNS} FROM rounds ORDER BY task_id, round_number"
        ).fetchall()
    grouped: dict[int, list[Round]] = {}
    for row in rows:
        item = _row_to_round(row)
        grouped.setdefault(item.task_id, []).append(item)
    return grouped


def _select_round(connection, task_id: int, round_number: int):
    return connection.execute(
        f"SELECT {COLUMNS} FROM rounds WHERE task_id = ? AND round_number = ?",
        (task_id, round_number),
    ).fetchone()


def _row_to_round(row) -> Round:
    values = row[6:]
    summary = None
    if any(value is not None for value in values):
        summary = {"round_key": row[2]}
        for index, column in enumerate(SUMMARY_COLUMNS):
            summary[column] = row[6 + index]
    return Round(
        task_id=row[0],
        round_number=row[1],
        round_key=row[2],
        state=row[3],
        started_at=row[4],
        finished_at=row[5],
        summary=summary,
    )
