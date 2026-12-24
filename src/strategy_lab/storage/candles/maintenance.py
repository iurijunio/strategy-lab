import os
from dataclasses import dataclass
from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.platform.links import is_link
from strategy_lab.storage.candles.reader import (
    NOT_FOUND_HINT,
    read_all_candles_without_cut,
)
from strategy_lab.storage.candles.catalog import (
    CatalogEntry,
    delete_instrument,
    list_entries,
)
from strategy_lab.storage.database import DATABASE_FILENAME
from strategy_lab.storage.queue.candle_files import task_ids_pinning_instrument
from trading_core.candles.signature import signature as candle_signature

DELETE_HINT = "Close programs using the folder and run the delete command again."
IN_USE_HINT = "Delete the tasks that use these candles first and try again."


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
        if (path / DATABASE_FILENAME).is_file():
            in_use = task_ids_pinning_instrument(path, instrument)
            if in_use:
                raise _in_use(instrument, in_use)
        if is_link(path / "candles"):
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


def _in_use(instrument: str, task_ids: list[int]) -> SlabError:
    listed = ", ".join(str(task_id) for task_id in task_ids)
    return SlabError(
        "candles_in_use",
        f"Candles for instrument '{instrument}' are pinned by tasks: {listed}.",
        IN_USE_HINT,
    )


def _remove_instrument_folder(instrument: str, folder: Path) -> None:
    try:
        _remove_path(folder)
    except OSError as exc:
        raise _delete_error(instrument, folder, str(exc)) from None


def _remove_path(path: Path) -> None:
    if is_link(path) or not path.is_dir():
        path.unlink()
        return
    for child in path.iterdir():
        _remove_path(child)
    path.rmdir()


def _delete_error(instrument: str, folder: Path, reason: str) -> SlabError:
    relative = f"candles/{instrument}"
    return SlabError(
        "internal_error",
        f"Cannot delete stored candle folder '{relative}' at '{folder}': {reason}.",
        DELETE_HINT,
    )
