import sqlite3
from pathlib import Path

from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.models import Attempt

COLUMNS = (
    "id, strategy, instrument, attempt_date, task_id, round_number, type, tests, "
    "regions_evaluated, tests_without_acceptable_region, sharpe_count, "
    "sharpe_mean, sharpe_variance, sharpe_best"
)


def write_attempt(
    transaction: sqlite3.Connection,
    *,
    strategy: str,
    instrument: str,
    attempt_date: str,
    task_id: int,
    round_number: int,
    task_type: str,
    tests: int,
    regions_evaluated: int,
    tests_without_acceptable_region: int,
    sharpe_count: int,
    sharpe_mean: float | None,
    sharpe_variance: float | None,
    sharpe_best: float | None,
) -> None:
    transaction.execute(
        "INSERT INTO attempts ("
        "strategy, instrument, attempt_date, task_id, round_number, type, tests, "
        "regions_evaluated, tests_without_acceptable_region, sharpe_count, "
        "sharpe_mean, sharpe_variance, sharpe_best"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            strategy,
            instrument,
            attempt_date,
            task_id,
            round_number,
            task_type,
            tests,
            regions_evaluated,
            tests_without_acceptable_region,
            sharpe_count,
            sharpe_mean,
            sharpe_variance,
            sharpe_best,
        ),
    )


def list_attempts(data_path: Path) -> list[Attempt]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            f"SELECT {COLUMNS} FROM attempts ORDER BY id"
        ).fetchall()
    return [_row_to_attempt(row) for row in rows]


def delete_attempts(
    data_path: Path,
    *,
    attempt_id: int | None = None,
) -> int:
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            if attempt_id is None:
                cursor = transaction.execute("DELETE FROM attempts")
            else:
                cursor = transaction.execute(
                    "DELETE FROM attempts WHERE id = ?", (attempt_id,)
                )
            return cursor.rowcount


def _row_to_attempt(row) -> Attempt:
    return Attempt(
        id=row[0],
        strategy=row[1],
        instrument=row[2],
        attempt_date=row[3],
        task_id=row[4],
        round_number=row[5],
        type=row[6],
        tests=row[7],
        regions_evaluated=row[8],
        tests_without_acceptable_region=row[9],
        sharpe_count=row[10],
        sharpe_mean=row[11],
        sharpe_variance=row[12],
        sharpe_best=row[13],
    )
