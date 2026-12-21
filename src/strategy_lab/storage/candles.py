import os
from dataclasses import dataclass
from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.candle_reader import (
    NOT_FOUND_HINT,
    read_all_candles_without_cut,
)
from strategy_lab.storage.catalog import (
    CatalogEntry,
    delete_instrument,
    list_entries,
)
from strategy_lab.storage.database import DATABASE_FILENAME
from trading_core.candles.signature import signature as candle_signature

DELETE_HINT = "Close programs using the folder and run the delete command again."


@dataclass(frozen=True)
class VerifyResult:
    instrument: str
    count: int
    months: int
    first_ts: int
    last_ts: int
    signature: str


@dataclass(frozen=True)
class DeleteResult:
    instrument: str
    deleted_candles: int
    deleted_months: int


def stored_entries(
    data_path: Path,
    instrument: str | None = None,
) -> list[CatalogEntry]:
    path = Path(data_path)
    if not (path / DATABASE_FILENAME).is_file():
        return []
    return list_entries(path, instrument)


def verify_candles(data_path: Path, instrument: str) -> VerifyResult:
    path = Path(data_path)
    if not (path / DATABASE_FILENAME).is_file():
        raise _not_found(instrument)
    with file_lock(path / "import.lock"):
        entries = stored_entries(path, instrument)
        if not entries:
            raise _not_found(instrument)
        candles = read_all_candles_without_cut(path, instrument)
    return VerifyResult(
        instrument=instrument,
        count=len(candles),
        months=len(entries),
        first_ts=int(candles.ts[0].astype("int64")),
        last_ts=int(candles.ts[-1].astype("int64")),
        signature=candle_signature(candles),
    )


def delete_candles(data_path: Path, instrument: str) -> DeleteResult:
    path = Path(data_path)
    folder = path / "candles" / instrument
    if not (path / DATABASE_FILENAME).is_file() and not os.path.lexists(folder):
        raise _not_found(instrument)
    if not path.is_dir():
        raise _not_found(instrument)
    with file_lock(path / "import.lock"):
        entries = stored_entries(path, instrument)
        present = os.path.lexists(folder)
        if not entries and not present:
            raise _not_found(instrument)
        if _is_link(path / "candles"):
            raise _delete_error(instrument, folder, "parent folder is a link")
        if entries:
            delete_instrument(path, instrument)
        if present:
            _remove_instrument_folder(instrument, folder)
    return DeleteResult(
        instrument=instrument,
        deleted_candles=sum(entry.candle_count for entry in entries),
        deleted_months=len(entries),
    )


def _not_found(instrument: str) -> SlabError:
    return SlabError(
        "candles_not_found",
        f"No stored candles found for instrument '{instrument}'.",
        NOT_FOUND_HINT,
    )


def _remove_instrument_folder(instrument: str, folder: Path) -> None:
    try:
        _remove_path(folder)
    except OSError as exc:
        raise _delete_error(instrument, folder, str(exc)) from None


def _remove_path(path: Path) -> None:
    if _is_link(path) or not path.is_dir():
        path.unlink()
        return
    for child in path.iterdir():
        _remove_path(child)
    path.rmdir()


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _delete_error(instrument: str, folder: Path, reason: str) -> SlabError:
    relative = f"candles/{instrument}"
    return SlabError(
        "internal_error",
        f"Cannot delete stored candle folder '{relative}' at '{folder}': {reason}.",
        DELETE_HINT,
    )
