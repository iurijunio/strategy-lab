import os
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.importing import import_candles
from strategy_lab.platform.data_path import resolve_data_path
from strategy_lab.platform.file_lock import LockWait
from strategy_lab.storage.candles.catalog import list_entries
from trading_core.instruments.clock import local_day
from trading_core.instruments.model import Instrument

IMPORT_DAYS_FOLDER = "import_days"
PASS_THROUGH_CODES = frozenset({"import_running", "memory_limit", "worker_interrupted"})


@dataclass(frozen=True)
class ImportWarning:
    code: str
    message: str


def marker_path(data_path: Path, instrument_name: str) -> Path:
    return Path(data_path) / IMPORT_DAYS_FOLDER / f"{instrument_name}.txt"


def read_import_day(data_path: Path, instrument_name: str) -> str | None:
    try:
        return (
            marker_path(data_path, instrument_name).read_text(encoding="utf-8").strip()
        )
    except FileNotFoundError:
        return None


def write_import_day(data_path: Path, instrument_name: str, day: date) -> None:
    path = marker_path(data_path, instrument_name)
    temp_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_path = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.stem}.", suffix=".tmp"
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(day.isoformat() + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "internal_error",
            f"Could not record the import day for '{instrument_name}': {reason}.",
            "Check that the data folder is writable and try again.",
        ) from None
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def remove_import_day(data_path: Path, instrument_name: str) -> None:
    path = marker_path(data_path, instrument_name)
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "internal_error",
            f"Could not remove the import day for '{instrument_name}': {reason}.",
            "Check that the data folder is writable and try again.",
        ) from None
    try:
        path.parent.rmdir()
    except OSError:
        pass


def local_import_day(instrument: Instrument, now: datetime | None = None) -> date:
    moment = datetime.now(timezone.utc) if now is None else now
    return local_day(moment, instrument)


def import_if_due(
    data_path: Path,
    root: Path,
    instrument_name: str,
    instrument: Instrument,
    *,
    now: datetime | None = None,
    lock_wait: LockWait | None = None,
) -> ImportWarning | None:
    day = local_import_day(instrument, now)
    if read_import_day(data_path, instrument_name) == day.isoformat() and list_entries(
        data_path, instrument_name
    ):
        return None
    try:
        loaded = load_config(root, "import")
        source_path = resolve_data_path(
            root.absolute(), loaded.fields["source_path"].value
        )
        import_candles(
            data_path,
            source_path,
            instrument_name,
            instrument,
            lock_wait=lock_wait,
        )
    except SlabError as exc:
        if exc.code in PASS_THROUGH_CODES:
            raise
        if list_entries(data_path, instrument_name):
            return ImportWarning(exc.code, exc.message)
        raise
    write_import_day(data_path, instrument_name, day)
    return None
