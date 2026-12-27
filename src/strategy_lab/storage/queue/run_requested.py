from pathlib import Path

from strategy_lab.storage.database import open_database, write_transaction


def mark_queued_run_requested(data_path: Path) -> int:
    return _set_queued_run_requested(data_path, True)


def unmark_queued_run_requested(data_path: Path) -> int:
    return _set_queued_run_requested(data_path, False)


def _set_queued_run_requested(data_path: Path, requested: bool) -> int:
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            cursor = transaction.execute(
                "UPDATE tasks SET run_requested = ? WHERE state = 'queued'",
                (int(requested),),
            )
            return cursor.rowcount
