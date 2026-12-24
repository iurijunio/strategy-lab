from datetime import datetime
from pathlib import Path

import numpy as np

from strategy_lab.errors import SlabError
from strategy_lab.storage.candles.catalog import CatalogEntry, list_entries
from strategy_lab.storage.queue.models import CandleFileRef
from trading_core.candles._arrays import to_micros
from trading_core.candles.cut import before, holdout_cut
from trading_core.candles.errors import CandleFileError
from trading_core.candles.model import Candles, concatenate, empty_candles
from trading_core.candles.signature import signature
from trading_core.candles.stored import read_stored

CANDLE_FORMAT_VERSION = 1
NOT_FOUND_HINT = "Import the candles for this instrument first."
CORRUPTED_HINT = "Delete the stored candle files and import the candles again."
HOLDOUT_HINT = "Import older candles or use fewer holdout months."
PinnedEntry = CatalogEntry | CandleFileRef


def read_candles_before(
    data_path: Path,
    instrument_name: str,
    cut: datetime,
) -> Candles:
    cut_value = to_micros(cut)
    cut_micros = int(cut_value.astype("int64"))
    entries = _entries(data_path, instrument_name)
    months = [
        load_candle_file(data_path, entry)
        for entry in entries
        if entry.first_ts < cut_micros
    ]
    if not months:
        return empty_candles()
    return before(concatenate(months), cut)


def read_all_candles_without_cut(
    data_path: Path,
    instrument_name: str,
) -> Candles:
    entries = _entries(data_path, instrument_name)
    return concatenate([load_candle_file(data_path, entry) for entry in entries])


def holdout_cut_for(
    data_path: Path,
    instrument_name: str,
    months: int,
) -> datetime:
    entries = _entries(data_path, instrument_name)
    return holdout_cut_from_bounds(
        min(entry.first_ts for entry in entries),
        max(entry.last_ts for entry in entries),
        months,
    )


def holdout_cut_from_bounds(
    first_ts: int,
    last_ts: int,
    months: int,
) -> datetime:
    last_day = np.datetime64(last_ts, "us").astype(datetime).date()
    try:
        cut = holdout_cut(last_day, months)
    except (ValueError, OverflowError):
        raise _holdout_error() from None
    cut_micros = int(to_micros(cut).astype("int64"))
    if first_ts >= cut_micros:
        raise _holdout_error()
    return cut


def _holdout_error() -> SlabError:
    return SlabError(
        "holdout_unavailable",
        "Stored candles do not reach before the holdout cut.",
        HOLDOUT_HINT,
    )


def _entries(data_path: Path, instrument_name: str) -> list[CatalogEntry]:
    entries = list_entries(data_path, instrument_name)
    if not entries:
        raise SlabError(
            "candles_not_found",
            f"No stored candles found for instrument '{instrument_name}'.",
            NOT_FOUND_HINT,
        )
    return entries


def load_candle_file(data_path: Path, entry: PinnedEntry) -> Candles:
    if entry.candle_format_version != CANDLE_FORMAT_VERSION:
        raise _corrupted(
            entry,
            f"uses candle format version {entry.candle_format_version}",
        )
    try:
        candles = read_stored(data_path / entry.relative_path)
    except CandleFileError as exc:
        raise _corrupted(entry, f"cannot be read: {exc.message}") from None
    if len(candles) != entry.candle_count:
        raise _corrupted(
            entry,
            f"has {len(candles)} candles, catalog says {entry.candle_count}",
        )
    if len(candles) == 0:
        raise _corrupted(entry, "has no candles")
    first_ts = int(candles.ts[0].astype("int64"))
    last_ts = int(candles.ts[-1].astype("int64"))
    if first_ts != entry.first_ts or last_ts != entry.last_ts:
        raise _corrupted(entry, "does not match the catalog period")
    if signature(candles) != entry.signature:
        raise _corrupted(entry, "does not match the catalog signature")
    return candles


def _corrupted(entry: PinnedEntry, reason: str) -> SlabError:
    return SlabError(
        "candles_corrupted",
        f"Stored candle file '{entry.relative_path}' {reason}.",
        CORRUPTED_HINT,
        file=entry.relative_path,
    )
