import os
from datetime import date
from pathlib import Path
from typing import Any

from strategy_lab.config.lock import config_lock
from strategy_lab.errors import SlabError
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.platform.links import is_link
from strategy_lab.uploads.common import (
    UploadSession,
    file_exists,
    file_too_large,
    require_instrument,
)
from strategy_lab.uploads.constants import (
    MAX_UPLOAD_BYTES,
    PARQUET_SUFFIX,
    SAVE_HINT,
    SOURCE_HINT,
    UPLOAD_PREFIX,
)
from strategy_lab.uploads.layout import (
    ensure_dir,
    existing_parts,
    format_moment,
    move_atomic,
    refuse_link,
)


def publish_upload(session: UploadSession, size_bytes: int) -> dict[str, Any]:
    if size_bytes > MAX_UPLOAD_BYTES:
        raise file_too_large()
    candles = read_upload(session.raw_path, session.instrument)
    parts = write_parts(session, candles)
    with (
        config_lock(session.root),
        file_lock(session.data_path / "import.lock"),
    ):
        check_sheet_unchanged(session)
        check_source_paths(session, parts)
        check_siblings(session)
        if existing_parts(session.folder, session.file_name):
            raise file_exists(session.file_name)
        check_overlap(session.folder, parts)
        sizes = publish_parts(session, parts)
    first_ts = int(candles.ts[0].astype("int64"))
    last_ts = int(candles.ts[-1].astype("int64"))
    return {
        "instrument": session.instrument_name,
        "file": session.file_name,
        "candles": len(candles),
        "first_candle": format_moment(first_ts),
        "last_candle": format_moment(last_ts),
        "size_bytes": sum(sizes),
    }


def check_sheet_unchanged(session: UploadSession) -> None:
    current = require_instrument(session.root, session.instrument_name)
    if current != session.instrument:
        raise SlabError(
            "source_busy",
            f"The sheet of instrument '{session.instrument_name}' changed "
            "during the upload.",
            "Check the instrument sheet and send the file again.",
        )


def check_siblings(session: UploadSession) -> None:
    for suffix in (".novo", ".velho"):
        sibling = session.source_path / f"{session.instrument.source_folder}{suffix}"
        if sibling.exists():
            raise SlabError(
                "source_busy",
                f"Source marker folder '{sibling.name}' exists.",
                "Wait until the source files stop changing and try again.",
            )


def check_source_paths(session: UploadSession, parts: list) -> None:
    refuse_link(session.source_path)
    folder = session.folder
    refuse_link(folder)
    for path in (session.source_path, folder):
        if os.path.lexists(path) and not path.is_dir():
            raise SlabError(
                "source_invalid",
                f"Source path '{path}' is not a folder.",
                "Check source_path and the instrument source_folder.",
            )
    for year, _, _ in parts:
        year_dir = folder / f"year={year}"
        refuse_link(year_dir)
        if os.path.lexists(year_dir) and not year_dir.is_dir():
            raise SlabError(
                "source_invalid",
                f"Source path '{year_dir}' is not a folder.",
                "Fix the source folder before sending the file.",
            )
        target = year_dir / f"{UPLOAD_PREFIX}{session.file_name}{PARQUET_SUFFIX}"
        refuse_link(target)


def publish_parts(session: UploadSession, parts: list) -> list[int]:
    moved = []
    created = []
    sizes = []
    folder = session.folder
    try:
        ensure_dir(session.source_path, created)
        ensure_dir(folder, created)
        for year, _, source_path in parts:
            year_dir = folder / f"year={year}"
            ensure_dir(year_dir, created)
            target = year_dir / source_path.name
            if os.path.lexists(target):
                refuse_link(target)
                raise file_exists(session.file_name)
            move_atomic(source_path, target)
            moved.append(target)
            sizes.append(target.stat().st_size)
    except BaseException as exc:
        for target in reversed(moved):
            try:
                target.unlink()
            except OSError:
                pass
        for directory in reversed(created):
            try:
                directory.rmdir()
            except OSError:
                pass
        if isinstance(exc, OSError):
            raise SlabError(
                "internal_error",
                f"Cannot publish uploaded candle files: {exc}",
                SAVE_HINT,
            ) from exc
        raise
    return sizes


def read_upload(path: Path, instrument: Any) -> Any:
    from trading_core.candles.errors import CandleFileError, SourceCandleError
    from trading_core.candles.source import read_source

    try:
        candles = read_source([path], instrument, None, end=date.max)
    except SourceCandleError as exc:
        detail = "; ".join(exc.examples)
        raise SlabError(
            "source_invalid",
            f"Invalid uploaded candles ({exc.kind}): {exc.total} invalid "
            f"rows. Examples: {detail}",
            SOURCE_HINT,
        ) from None
    except CandleFileError as exc:
        raise SlabError(
            "source_invalid",
            f"Invalid uploaded candle file: {exc.message}",
            SOURCE_HINT,
        ) from None
    if len(candles) == 0:
        raise SlabError(
            "source_invalid",
            "The uploaded file has no candles.",
            SOURCE_HINT,
        )
    return candles


def write_parts(session: UploadSession, candles: Any) -> list[tuple[str, Any, Path]]:
    import numpy as np

    labels = np.datetime_as_string(candles.ts.astype("datetime64[Y]"), unit="Y")
    parts = []
    for year in sorted(set(labels.tolist())):
        part = candles.select(labels == year)
        target = (
            session.temp_dir
            / "parts"
            / f"year={year}"
            / f"{UPLOAD_PREFIX}{session.file_name}{PARQUET_SUFFIX}"
        )
        write_parquet(target, session.instrument.source_symbol, part)
        values = np.ascontiguousarray(part.ts.astype("int64"))
        parts.append((year, values, target))
    return parts


def write_parquet(path: Path, symbol: str, candles: Any) -> None:
    import numpy as np
    from trading_core.candles.duckdb_session import memory_connection

    path.parent.mkdir(parents=True, exist_ok=True)
    escaped = symbol.replace("'", "''")
    arrays = {
        name: np.ascontiguousarray(getattr(candles, name))
        for name in ("ts", "open", "high", "low", "close", "volume")
    }
    try:
        with memory_connection() as connection:
            connection.register("candles", arrays)
            relation = connection.sql(
                f"SELECT '{escaped}' AS symbol, ts, open, high, low, close, "
                "volume FROM candles ORDER BY ts"
            )
            try:
                relation.write_parquet(str(path), compression="zstd")
            finally:
                relation.close()
        with open(path, "r+b") as handle:
            os.fsync(handle.fileno())
    except Exception as exc:
        raise SlabError(
            "internal_error",
            f"Cannot write uploaded candle file: {exc}",
            SAVE_HINT,
        ) from exc


def check_overlap(folder: Path, parts: list) -> None:
    import numpy as np

    for year, uploaded, _ in parts:
        year_dir = folder / f"year={year}"
        if not year_dir.is_dir() or is_link(year_dir):
            continue
        for path in sorted(year_dir.iterdir()):
            if not path.name.endswith(PARQUET_SUFFIX):
                continue
            refuse_link(path)
            if not path.is_file():
                continue
            existing = read_existing_minutes(path)
            if existing.size == 0:
                continue
            raise_overlap(np, existing, uploaded, path.name)


def read_existing_minutes(path: Path) -> Any:
    import numpy as np
    from trading_core.candles._arrays import split_nulls
    from trading_core.candles.duckdb_session import memory_connection

    try:
        with memory_connection() as connection:
            relation = connection.read_parquet(str(path))
            try:
                raw = relation.project("ts").fetchnumpy()
            finally:
                relation.close()
    except Exception as exc:
        raise SlabError(
            "source_invalid",
            f"Cannot check existing source file '{path.name}': {exc}",
            "Fix or move the existing source file and try again.",
        ) from exc
    values = raw.get("ts")
    if values is None:
        raise SlabError(
            "source_invalid",
            f"Existing source file '{path.name}' has no ts column.",
            "Fix or move the existing source file and try again.",
        )
    data, nulls = split_nulls(values)
    if nulls.any():
        raise SlabError(
            "source_invalid",
            f"Existing source file '{path.name}' has a null timestamp.",
            "Fix or move the existing source file and try again.",
        )
    return np.asarray(data).astype("datetime64[us]").astype("int64")


def raise_overlap(np, existing: Any, uploaded: Any, filename: str) -> None:
    order = np.sort(existing)
    indices = np.searchsorted(order, uploaded)
    found = indices < len(order)
    mask = np.zeros(len(uploaded), dtype=bool)
    mask[found] = order[indices[found]] == uploaded[found]
    total = int(mask.sum())
    if total == 0:
        return
    examples = uploaded[mask][:5]
    detail = ", ".join(format_moment(int(value)) for value in examples)
    raise SlabError(
        "source_invalid",
        f"Uploaded candles repeat {total} minutes already in source file "
        f"'{filename}': {detail}.",
        "Remove the repeated minutes or delete the existing source file first.",
    )
