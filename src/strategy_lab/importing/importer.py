from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

import strategy_lab.importing.source as source
from strategy_lab.errors import SlabError
from strategy_lab.importing.result import ImportResult
from strategy_lab.importing.storage import (
    WRITE_HINT,
    check_links,
    cleanup_untracked,
    write_month,
)
from strategy_lab.platform.file_lock import LockWait, file_lock
from strategy_lab.storage.candles.reader import read_all_candles_without_cut
from strategy_lab.storage.candles.catalog import (
    CatalogEntry,
    list_entries,
    replace_months,
)
from strategy_lab.storage.queue.candle_files import list_instrument_candle_files
from trading_core.candles._arrays import to_micros
from trading_core.candles.model import FIELDS, Candles, empty_candles
from trading_core.candles.signature import signature
from trading_core.instruments.clock import local_day
from trading_core.instruments.model import Instrument

WINDOW_DAYS = 30
SETTINGS_HINT = (
    "Delete the tasks that use these candles, delete the stored candles for this "
    "instrument and import again."
)
MISSING_HINT = "Restore the missing candles in the source before importing again."
EMPTY_HINT = "Check the source folder and the instrument sheet."
CLOCK_HINT = (
    "Fix the device date and time, or, if the candles were imported with a wrong "
    "clock, delete them and import again."
)


def import_candles(
    data_path: Path,
    source_path: Path,
    instrument_name: str,
    instrument: Instrument,
    *,
    read_all: bool = False,
    now: datetime | None = None,
    lock_wait: LockWait | None = None,
    lock_held: bool = False,
) -> ImportResult:
    data_path = Path(data_path)
    source_path = Path(source_path)
    if lock_held:
        return _import_locked(
            data_path,
            source_path,
            instrument_name,
            instrument,
            read_all=read_all,
            now=now,
        )
    with file_lock(data_path / "import.lock", lock_wait=lock_wait):
        return _import_locked(
            data_path,
            source_path,
            instrument_name,
            instrument,
            read_all=read_all,
            now=now,
        )


def _import_locked(
    data_path: Path,
    source_path: Path,
    instrument_name: str,
    instrument: Instrument,
    *,
    read_all: bool,
    now: datetime | None,
) -> ImportResult:
    moment = _now(now)
    check_links(data_path, instrument_name)
    entries = list_entries(data_path, instrument_name)
    _check_settings(entries, instrument)
    end = local_day(moment, instrument)
    _check_clock(entries, end)
    source.cleanup_temp_dirs(data_path)
    folder = source_path / instrument.source_folder
    source.check_siblings(source_path, instrument.source_folder)
    source.discover_files(folder)
    start = _window_start(entries, read_all)
    start_year = start.year if start is not None else None
    temp_dir = source.make_temp_dir(data_path)
    try:
        try:
            before = source.take_snapshot(folder)
            source.check_siblings(source_path, instrument.source_folder)
            files = source.discover_files(folder)
            required = source.select_files(files, folder, start_year)
            copied = source.copy_files(folder, required, temp_dir)
            after = source.take_snapshot(folder)
        except (FileNotFoundError, PermissionError) as exc:
            raise source.busy_error(f"Source files changed during copy: {exc}") from exc
        except OSError as exc:
            raise SlabError(
                "internal_error",
                f"Cannot copy the source files: {exc}",
                WRITE_HINT,
            ) from exc
        source.check_siblings(source_path, instrument.source_folder)
        if after != before:
            raise source.busy_error("Source files changed during copy.")
        source_candles = source.read_candles(copied, instrument, start, end)
    finally:
        source.remove_temp_dir(temp_dir)

    if not entries and len(source_candles) == 0:
        raise SlabError(
            "source_invalid",
            "The source has no candles before today.",
            EMPTY_HINT,
        )
    stored = (
        read_all_candles_without_cut(data_path, instrument_name)
        if entries
        else empty_candles()
    )
    _check_missing(stored, source_candles, start, end)
    added, corrected = _count_changes(source_candles, stored)
    source_months = source_candles.split_by_month()
    stored_months = _window(stored, start, end).split_by_month()
    by_month = {entry.month: entry for entry in entries}
    pinned_versions = {}
    for item in list_instrument_candle_files(data_path, instrument_name):
        current = pinned_versions.get(item.month, 0)
        if item.version > current:
            pinned_versions[item.month] = item.version
    pending = []
    for month in sorted(source_months):
        month_candles = source_months[month]
        old = stored_months.get(month)
        if old is not None and signature(old) == signature(month_candles):
            continue
        entry = by_month.get(month)
        current_version = entry.version if entry is not None else 0
        version = max(current_version, pinned_versions.get(month, 0)) + 1
        pending.append((month, version, month_candles))
    cleanup_untracked(data_path, instrument_name, entries)
    imported_at = moment.astimezone(timezone.utc).isoformat()
    origin = str(folder)
    new_entries = [
        write_month(
            data_path,
            instrument_name,
            instrument,
            month,
            version,
            month_candles,
            origin,
            imported_at,
        )
        for month, version, month_candles in pending
    ]
    if new_entries:
        replace_months(data_path, instrument_name, new_entries)
    final_entries = list_entries(data_path, instrument_name)
    cleanup_untracked(data_path, instrument_name, final_entries)
    return _result(
        instrument_name,
        added,
        corrected,
        pending,
        final_entries,
    )


def _now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return now


def _check_settings(entries: list[CatalogEntry], instrument: Instrument) -> None:
    for entry in entries:
        differences = []
        if entry.price_scale != instrument.price_scale:
            differences.append("price_scale")
        if entry.timezone != instrument.timezone:
            differences.append("timezone")
        if entry.clock_offset_minutes != instrument.clock_offset_minutes:
            differences.append("clock_offset_minutes")
        if differences:
            raise SlabError(
                "source_invalid",
                "Stored candles use different instrument settings: "
                + ", ".join(differences)
                + ".",
                SETTINGS_HINT,
            )


def _check_clock(entries: list[CatalogEntry], today: date) -> None:
    if not entries:
        return
    last_ts = max(entry.last_ts for entry in entries)
    last_day = np.datetime64(last_ts, "us").astype(datetime).date()
    if last_day >= today:
        raise SlabError(
            "device_clock_behind",
            f"Stored candles reach {last_day}, but today is {today}.",
            CLOCK_HINT,
        )


def _window_start(entries: list[CatalogEntry], read_all: bool) -> date | None:
    if read_all or not entries:
        return None
    last_ts = max(entry.last_ts for entry in entries)
    last_moment = np.datetime64(last_ts, "us").astype(datetime)
    shifted = last_moment - timedelta(days=WINDOW_DAYS)
    return shifted.date().replace(day=1)


def _window(candles: Candles, start: date | None, end: date) -> Candles:
    mask = candles.ts < to_micros(end)
    if start is not None:
        mask &= candles.ts >= to_micros(start)
    return candles.select(mask)


def _check_missing(
    stored: Candles,
    source_candles: Candles,
    start: date | None,
    end: date,
) -> None:
    stored_window = _window(stored, start, end)
    if len(stored_window) == 0:
        return
    indices = np.searchsorted(source_candles.ts, stored_window.ts)
    found = indices < len(source_candles.ts)
    match = np.zeros(len(stored_window), dtype=bool)
    if found.any():
        match[found] = source_candles.ts[indices[found]] == stored_window.ts[found]
    missing = ~match
    if not missing.any():
        return
    count = int(missing.sum())
    examples = np.datetime_as_string(stored_window.ts[missing][:5], unit="s")
    detail = ", ".join(str(item) for item in examples)
    raise SlabError(
        "source_missing_candles",
        f"Source is missing {count} stored candles: {detail}.",
        MISSING_HINT,
    )


def _count_changes(source_candles: Candles, stored: Candles) -> tuple[int, int]:
    if len(source_candles) == 0:
        return 0, 0
    indices = np.searchsorted(stored.ts, source_candles.ts)
    found = indices < len(stored.ts)
    match = np.zeros(len(source_candles), dtype=bool)
    if found.any():
        match[found] = stored.ts[indices[found]] == source_candles.ts[found]
    added = int((~match).sum())
    corrected_mask = np.zeros(len(source_candles), dtype=bool)
    if match.any():
        stored_indices = indices[match]
        for name in FIELDS:
            if name == "ts":
                continue
            corrected_mask[match] |= (
                getattr(source_candles, name)[match]
                != getattr(stored, name)[stored_indices]
            )
    return added, int(corrected_mask.sum())


def _result(
    instrument_name: str,
    added: int,
    corrected: int,
    pending: list[tuple[str, int, Candles]],
    entries: list[CatalogEntry],
) -> ImportResult:
    months = tuple(month for month, _, _ in pending)
    total = sum(entry.candle_count for entry in entries)
    first_ts = min((entry.first_ts for entry in entries), default=None)
    last_ts = max((entry.last_ts for entry in entries), default=None)
    return ImportResult(
        instrument_name,
        added,
        corrected,
        months,
        total,
        first_ts,
        last_ts,
    )
