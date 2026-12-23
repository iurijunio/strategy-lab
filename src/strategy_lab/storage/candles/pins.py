import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from strategy_lab.errors import SlabError
from strategy_lab.platform.file_lock import LockWait, file_lock
from strategy_lab.storage.candles.catalog import CatalogEntry, list_entries
from strategy_lab.storage.candles.reader import (
    CORRUPTED_HINT,
    HOLDOUT_HINT,
    NOT_FOUND_HINT,
    holdout_cut_for,
    holdout_cut_from_bounds,
    load_candle_file,
)
from strategy_lab.storage.queue.candle_files import (
    list_task_candle_files,
    pin_candle_files,
)
from strategy_lab.storage.queue.errors import task_not_found
from strategy_lab.storage.queue.models import CandleFileRef, Task
from strategy_lab.storage.queue.tasks import get_task, update_task
from trading_core.candles._arrays import to_micros
from trading_core.candles.cut import before
from trading_core.candles.model import Candles, concatenate

PIN_HINT = "Pin the candles again from the task."
CUT_HINT = "Pin the task candles again."


@dataclass(frozen=True)
class PinnedVersion:
    task_id: int
    instrument: str
    signature: str
    cut: datetime


@dataclass(frozen=True)
class PinnedCandles:
    task_id: int
    instrument: str
    signature: str
    cut: datetime
    price_scale: int
    timezone: str
    clock_offset_minutes: int
    candles: Candles


def combined_signature(files: list[CandleFileRef]) -> str:
    digest = hashlib.sha256()
    ordered = sorted(files, key=lambda item: (item.instrument, item.month))
    for item in ordered:
        digest.update(item.month.encode("ascii"))
        digest.update(b"\0")
        digest.update(item.signature.encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def pin_task_candles(
    data_path: Path,
    task_id: int,
    holdout_months: int,
    *,
    lock_wait: LockWait | None = None,
) -> PinnedVersion:
    path = Path(data_path)
    with file_lock(path / "import.lock", lock_wait=lock_wait):
        task = get_task(path, task_id)
        if task is None:
            raise task_not_found(task_id)
        existing = list_task_candle_files(path, task_id)
        if existing:
            return _reuse_pin(path, task_id, task, existing, holdout_months)
        instrument_name = task.instrument
        entries = list_entries(path, instrument_name)
        if not entries:
            raise SlabError(
                "candles_not_found",
                f"No stored candles found for instrument '{instrument_name}'.",
                NOT_FOUND_HINT,
            )
        cut = holdout_cut_for(path, instrument_name, holdout_months)
        files = [_ref_from_entry(entry) for entry in entries]
        combined = combined_signature(files)
        pin_candle_files(path, task_id, files)
        updated = update_task(
            path,
            task_id,
            candle_signature=combined,
            holdout_cut=_format_cut(cut),
        )
        if updated is None:
            raise task_not_found(task_id)
        return PinnedVersion(task_id, instrument_name, combined, cut)


def read_task_candles(data_path: Path, task_id: int) -> PinnedCandles:
    path = Path(data_path)
    task = get_task(path, task_id)
    if task is None:
        raise task_not_found(task_id)
    files = list_task_candle_files(path, task_id)
    if not files:
        raise SlabError(
            "candles_not_found",
            f"Task {task_id} has no pinned candle files.",
            PIN_HINT,
        )
    _check_settings(files)
    if task.holdout_cut is None:
        raise SlabError(
            "holdout_unavailable",
            f"Task {task_id} has no fixed holdout cut.",
            CUT_HINT,
        )
    cut = _parse_cut(task.holdout_cut)
    cut_micros = int(to_micros(cut).astype("int64"))
    months = [
        load_candle_file(path, item) for item in files if item.first_ts < cut_micros
    ]
    if not months:
        raise SlabError(
            "holdout_unavailable",
            f"Task {task_id} has no pinned candles before the holdout cut.",
            HOLDOUT_HINT,
        )
    candles = before(concatenate(months), cut)
    signature = task.candle_signature
    if signature is None:
        signature = combined_signature(files)
    first = files[0]
    return PinnedCandles(
        task_id=task_id,
        instrument=first.instrument,
        signature=signature,
        cut=cut,
        price_scale=first.price_scale,
        timezone=first.timezone,
        clock_offset_minutes=first.clock_offset_minutes,
        candles=candles,
    )


def _reuse_pin(
    data_path: Path,
    task_id: int,
    task: Task,
    existing: list[CandleFileRef],
    holdout_months: int,
) -> PinnedVersion:
    if any(item.instrument != task.instrument for item in existing):
        raise ValueError(
            f"Candle file pins of task {task_id} belong to another instrument"
        )
    signature = task.candle_signature
    if signature is None:
        signature = combined_signature(existing)
    cut_text = task.holdout_cut
    if cut_text is None:
        first_ts = min(item.first_ts for item in existing)
        last_ts = max(item.last_ts for item in existing)
        cut = holdout_cut_from_bounds(first_ts, last_ts, holdout_months)
    else:
        cut = _parse_cut(cut_text)
    if task.candle_signature is None or task.holdout_cut is None:
        update_task(
            data_path,
            task_id,
            candle_signature=signature,
            holdout_cut=_format_cut(cut),
        )
    return PinnedVersion(
        task_id=task_id,
        instrument=existing[0].instrument,
        signature=signature,
        cut=cut,
    )


def _ref_from_entry(entry: CatalogEntry) -> CandleFileRef:
    return CandleFileRef(
        instrument=entry.instrument,
        month=entry.month,
        version=entry.version,
        relative_path=entry.relative_path,
        signature=entry.signature,
        candle_format_version=entry.candle_format_version,
        candle_count=entry.candle_count,
        first_ts=entry.first_ts,
        last_ts=entry.last_ts,
        price_scale=entry.price_scale,
        timezone=entry.timezone,
        clock_offset_minutes=entry.clock_offset_minutes,
    )


def _check_settings(files: list[CandleFileRef]) -> None:
    first = files[0]
    for item in files[1:]:
        if (
            item.price_scale != first.price_scale
            or item.timezone != first.timezone
            or item.clock_offset_minutes != first.clock_offset_minutes
        ):
            raise SlabError(
                "candles_corrupted",
                "Pinned candle files use different instrument settings.",
                CORRUPTED_HINT,
            )


def _format_cut(cut: datetime) -> str:
    return str(np.datetime_as_string(np.datetime64(cut, "us"), unit="s"))


def _parse_cut(text: str) -> datetime:
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        raise SlabError(
            "holdout_unavailable",
            f"Stored holdout cut '{text}' is not a valid date.",
            CUT_HINT,
        ) from None
    if value.tzinfo is not None:
        raise SlabError(
            "holdout_unavailable",
            "Stored holdout cut must be a local date without timezone.",
            CUT_HINT,
        )
    return value
