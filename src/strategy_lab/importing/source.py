import shutil
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

from strategy_lab.errors import SlabError
from strategy_lab.platform.links import is_link
from trading_core.candles.errors import CandleFileError, SourceCandleError
from trading_core.candles.model import Candles, empty_candles
from trading_core.candles.source import read_source
from trading_core.instruments.model import Instrument

TEMP_PREFIX = ".import-tmp-"
SOURCE_BUSY_HINT = "Wait until the source files stop changing and try again."
SOURCE_MISSING_HINT = (
    "Check source_path and that the instrument folder has Parquet files."
)
SOURCE_INVALID_HINT = "Fix or export the source candles again and retry the import."


@dataclass(frozen=True)
class SourceSnapshot:
    identity: tuple[int, int]
    files: tuple[tuple[str, int, int], ...]


def busy_error(message: str) -> SlabError:
    return SlabError("source_busy", message, SOURCE_BUSY_HINT)


def check_siblings(source_path: Path, folder_name: str) -> None:
    for suffix in (".novo", ".velho"):
        sibling = source_path / f"{folder_name}{suffix}"
        if sibling.exists():
            raise busy_error(f"Source marker folder '{sibling.name}' exists.")


def discover_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        raise SlabError(
            "source_not_found",
            f"Source folder '{folder}' was not found.",
            SOURCE_MISSING_HINT,
        )
    files = sorted(path for path in folder.glob("year=*/*.parquet") if path.is_file())
    if not files:
        raise SlabError(
            "source_not_found",
            f"No Parquet files found in source folder '{folder}'.",
            SOURCE_MISSING_HINT,
        )
    return files


def select_files(files: list[Path], folder: Path, start_year: int | None) -> list[Path]:
    if start_year is None:
        return list(files)
    selected = []
    for path in files:
        year_text = path.relative_to(folder).parts[0][5:]
        if len(year_text) != 4 or not year_text.isdigit():
            continue
        if int(year_text) >= start_year:
            selected.append(path)
    return selected


def take_snapshot(folder: Path) -> SourceSnapshot:
    info = folder.stat()
    files = []
    for path in folder.glob("year=*/*.parquet"):
        if not path.is_file():
            continue
        stat = path.stat()
        relative = path.relative_to(folder).as_posix()
        files.append((relative, stat.st_size, stat.st_mtime_ns))
    files.sort()
    return SourceSnapshot((info.st_dev, info.st_ino), tuple(files))


def make_temp_dir(data_path: Path) -> Path:
    temp_dir = data_path / f"{TEMP_PREFIX}{uuid4().hex}"
    temp_dir.mkdir(parents=True, exist_ok=False)
    return temp_dir


def remove_temp_dir(temp_dir: Path) -> None:
    shutil.rmtree(temp_dir, ignore_errors=True)


def cleanup_temp_dirs(data_path: Path) -> None:
    for path in data_path.glob(f"{TEMP_PREFIX}*"):
        if not is_link(path) and path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                path.unlink()
            except OSError:
                pass


def copy_file(source: Path, target: Path) -> None:
    with open(source, "rb") as reader, open(target, "wb") as writer:
        shutil.copyfileobj(reader, writer)


def copy_files(folder: Path, files: list[Path], temp_dir: Path) -> list[Path]:
    copied = []
    for source_path in files:
        relative = source_path.relative_to(folder)
        target = temp_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        copy_file(source_path, target)
        copied.append(target)
    return copied


def read_candles(
    paths: list[Path],
    instrument: Instrument,
    start: date | datetime | None,
    end: date | datetime,
) -> Candles:
    if not paths:
        return empty_candles()
    try:
        return read_source(paths, instrument, start=start, end=end)
    except SourceCandleError as exc:
        detail = "; ".join(exc.examples)
        raise SlabError(
            "source_invalid",
            f"Invalid source candles ({exc.kind}): {exc.total} invalid rows. "
            f"Examples: {detail}",
            SOURCE_INVALID_HINT,
        ) from None
    except CandleFileError as exc:
        raise SlabError(
            "source_invalid",
            f"Invalid source candle file: {exc.message}",
            SOURCE_INVALID_HINT,
        ) from None
