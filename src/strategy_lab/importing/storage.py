from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.platform.links import is_link
from strategy_lab.storage.candles.reader import CANDLE_FORMAT_VERSION
from strategy_lab.storage.candles.catalog import CatalogEntry
from strategy_lab.storage.database import DATABASE_FILENAME
from strategy_lab.storage.queue.candle_files import list_instrument_candle_files
from trading_core.candles.errors import CandleFileError
from trading_core.candles.model import Candles
from trading_core.candles.signature import signature
from trading_core.candles.stored import read_stored, write_stored
from trading_core.instruments.model import Instrument

CORRUPTED_HINT = "Delete the stored candle files and import the candles again."
WRITE_HINT = "Check free space and permissions on the data folder."
LINK_HINT = "Remove the link and import the candles again."


def delete_file(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def check_links(data_path: Path, instrument_name: str) -> None:
    root = data_path / "candles"
    _check_link(data_path, root)
    if not root.is_dir():
        return
    folder = root / instrument_name
    _check_link(data_path, folder)
    if folder.is_dir():
        _check_below(data_path, folder)


def _check_below(data_path: Path, folder: Path) -> None:
    for path in sorted(folder.iterdir()):
        _check_link(data_path, path)
        if path.is_dir():
            _check_below(data_path, path)


def _check_link(data_path: Path, path: Path) -> None:
    if is_link(path):
        raise SlabError(
            "data_path_unusable",
            f"Stored candle path '{path.relative_to(data_path).as_posix()}' is a link.",
            LINK_HINT,
        )


def cleanup_untracked(
    data_path: Path,
    instrument_name: str,
    entries: list[CatalogEntry],
) -> None:
    root = data_path / "candles"
    folder = root / instrument_name
    if is_link(root) or is_link(folder) or not folder.is_dir():
        return
    tracked = {entry.relative_path for entry in entries}
    if (data_path / DATABASE_FILENAME).is_file():
        tracked.update(
            item.relative_path
            for item in list_instrument_candle_files(data_path, instrument_name)
        )
    _clean_folder(data_path, folder, tracked)


def _clean_folder(data_path: Path, folder: Path, tracked: set[str]) -> None:
    for path in sorted(folder.iterdir()):
        if is_link(path):
            continue
        if path.is_dir():
            _clean_folder(data_path, path, tracked)
        elif path.is_file():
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
