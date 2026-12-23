from collections.abc import Sequence
from pathlib import Path

from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.errors import require_task
from strategy_lab.storage.queue.models import CandleFileRef

COLUMNS = (
    "instrument, month, version, relative_path, signature, "
    "candle_format_version, candle_count, first_ts, last_ts, "
    "price_scale, timezone, clock_offset_minutes"
)
INSERT_SQL = (
    "INSERT INTO task_candle_files (task_id, "
    + COLUMNS
    + ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


def pin_candle_files(
    data_path: Path,
    task_id: int,
    files: Sequence[CandleFileRef],
) -> None:
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            require_task(transaction, task_id)
            for file in files:
                path = file.relative_path.replace("\\", "/")
                existing = transaction.execute(
                    f"SELECT {COLUMNS} FROM task_candle_files "
                    "WHERE task_id = ? AND instrument = ? AND month = ?",
                    (task_id, file.instrument, file.month),
                ).fetchone()
                expected = (
                    file.instrument,
                    file.month,
                    file.version,
                    path,
                    file.signature,
                    file.candle_format_version,
                    file.candle_count,
                    file.first_ts,
                    file.last_ts,
                    file.price_scale,
                    file.timezone,
                    file.clock_offset_minutes,
                )
                if existing is None:
                    transaction.execute(
                        INSERT_SQL,
                        (task_id, *expected),
                    )
                elif tuple(existing) != expected:
                    raise ValueError(
                        f"Candle file pin for task {task_id}, instrument"
                        f" '{file.instrument}', month '{file.month}' cannot change"
                    )


def list_task_candle_files(
    data_path: Path,
    task_id: int,
) -> list[CandleFileRef]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            f"SELECT {COLUMNS} FROM task_candle_files WHERE task_id = ? "
            "ORDER BY instrument, month",
            (task_id,),
        ).fetchall()
    return [CandleFileRef(*row) for row in rows]


def list_instrument_candle_files(
    data_path: Path,
    instrument: str,
) -> list[CandleFileRef]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            f"SELECT {COLUMNS} FROM task_candle_files WHERE instrument = ? "
            "ORDER BY instrument, month",
            (instrument,),
        ).fetchall()
    return [CandleFileRef(*row) for row in rows]


def task_ids_pinning_instrument(
    data_path: Path,
    instrument: str,
) -> list[int]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            "SELECT DISTINCT task_id FROM task_candle_files WHERE instrument = ? "
            "ORDER BY task_id",
            (instrument,),
        ).fetchall()
    return [int(row[0]) for row in rows]


def is_candle_file_in_use(
    data_path: Path,
    instrument: str,
    month: str,
    version: int,
) -> bool:
    with open_database(data_path) as connection:
        row = connection.execute(
            "SELECT 1 FROM task_candle_files "
            "WHERE instrument = ? AND month = ? AND version = ? LIMIT 1",
            (instrument, month, version),
        ).fetchone()
    return row is not None
