from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from strategy_lab.storage.database import open_database, write_transaction

COLUMNS = (
    "instrument, month, version, relative_path, candle_format_version, "
    "signature, candle_count, first_ts, last_ts, price_scale, timezone, "
    "clock_offset_minutes, origin, imported_at"
)
INSERT_SQL = (
    "INSERT INTO candle_files ("
    + COLUMNS
    + ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


@dataclass(frozen=True)
class CatalogEntry:
    instrument: str
    month: str
    version: int
    relative_path: str
    candle_format_version: int
    signature: str
    candle_count: int
    first_ts: int
    last_ts: int
    price_scale: int
    timezone: str
    clock_offset_minutes: int
    origin: str
    imported_at: str


def list_entries(
    data_path: Path,
    instrument: str | None = None,
) -> list[CatalogEntry]:
    query = f"SELECT {COLUMNS} FROM candle_files"
    parameters: tuple[str, ...] = ()
    if instrument is not None:
        query += " WHERE instrument = ?"
        parameters = (instrument,)
    query += " ORDER BY instrument, month"
    with open_database(data_path) as connection:
        rows = connection.execute(query, parameters).fetchall()
    return [CatalogEntry(*row) for row in rows]


def replace_months(
    data_path: Path,
    instrument: str,
    entries: Sequence[CatalogEntry],
) -> None:
    for entry in entries:
        if entry.instrument != instrument:
            raise ValueError(
                f"Entry instrument {entry.instrument!r} does not match {instrument!r}"
            )
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            for entry in entries:
                transaction.execute(
                    "DELETE FROM candle_files WHERE instrument = ? AND month = ?",
                    (instrument, entry.month),
                )
                transaction.execute(
                    INSERT_SQL,
                    (
                        entry.instrument,
                        entry.month,
                        entry.version,
                        entry.relative_path.replace("\\", "/"),
                        entry.candle_format_version,
                        entry.signature,
                        entry.candle_count,
                        entry.first_ts,
                        entry.last_ts,
                        entry.price_scale,
                        entry.timezone,
                        entry.clock_offset_minutes,
                        entry.origin,
                        entry.imported_at,
                    ),
                )


def delete_instrument(data_path: Path, instrument: str) -> None:
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                "DELETE FROM candle_files WHERE instrument = ?",
                (instrument,),
            )
