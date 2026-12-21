from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.storage.candle_reader import CANDLE_FORMAT_VERSION
from strategy_lab.storage.catalog import CatalogEntry
from trading_core.candles.errors import CandleFileError
from trading_core.candles.model import Candles
from trading_core.candles.signature import signature
from trading_core.candles.stored import read_stored, write_stored
from trading_core.instruments.model import Instrument

CORRUPTED_HINT = "Delete the stored candle files and import the candles again."
WRITE_HINT = "Check free space and permissions on the data folder."


def delete_file(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def cleanup_untracked(
    data_path: Path,
    instrument_name: str,
    entries: list[CatalogEntry],
) -> None:
    folder = data_path / "candles" / instrument_name
    if not folder.exists():
        return
    tracked = {entry.relative_path for entry in entries}
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(data_path).as_posix()
        if relative not in tracked:
            delete_file(path)


def write_month(
    data_path: Path,
    instrument_name: str,
    instrument: Instrument,
    month: str,
    version: int,
    candles: Candles,
    origin: str,
    imported_at: str,
) -> CatalogEntry:
    relative = f"candles/{instrument_name}/{month}/v{version}.parquet"
    target = data_path / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        write_stored(target, candles)
    except (CandleFileError, OSError) as exc:
        raise SlabError(
            "internal_error",
            f"Cannot write candle file '{relative}': {exc}",
            WRITE_HINT,
        ) from None
    try:
        stored = read_stored(target)
    except CandleFileError as exc:
        raise SlabError(
            "candles_corrupted",
            f"Written candle file '{relative}' cannot be read: {exc.message}",
            CORRUPTED_HINT,
            file=relative,
        ) from None
    if stored != candles:
        raise SlabError(
            "candles_corrupted",
            f"Written candle file '{relative}' does not match source candles.",
            CORRUPTED_HINT,
            file=relative,
        )
    return CatalogEntry(
        instrument=instrument_name,
        month=month,
        version=version,
        relative_path=relative,
        candle_format_version=CANDLE_FORMAT_VERSION,
        signature=signature(candles),
        candle_count=len(candles),
        first_ts=int(candles.ts[0].astype("int64")),
        last_ts=int(candles.ts[-1].astype("int64")),
        price_scale=instrument.price_scale,
        timezone=instrument.timezone,
        clock_offset_minutes=instrument.clock_offset_minutes,
        origin=origin,
        imported_at=imported_at,
    )
