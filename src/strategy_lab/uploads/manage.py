import os
from datetime import datetime
from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.platform.links import is_link
from strategy_lab.uploads.common import (
    delete_name,
    file_not_found,
    require_instrument,
)
from strategy_lab.uploads.constants import SOURCE_HINT
from strategy_lab.uploads.layout import (
    data_path,
    existing_parts,
    import_lock,
    iter_year_dirs,
    refuse_link,
    source_path,
    upload_name,
)


def list_files(root: Path, instrument_name: str) -> dict[str, Any]:
    instrument = require_instrument(root, instrument_name)
    folder = _folder(root, instrument)
    if os.path.lexists(folder) and not folder.is_dir():
        raise SlabError(
            "source_invalid",
            f"Source path '{folder}' is not a folder.",
            "Check the instrument source_folder and the import source_path.",
        )
    groups: dict[str, list[Path]] = {}
    for year_dir in iter_year_dirs(folder):
        for path in sorted(year_dir.iterdir()):
            name = upload_name(path.name)
            if name is None:
                continue
            refuse_link(path)
            if path.is_file():
                groups.setdefault(name, []).append(path)
    if not groups:
        return {"instrument": instrument_name, "files": []}
    from trading_core.candles.duckdb_session import memory_connection

    items = []
    with memory_connection() as connection:
        for name in sorted(groups):
            items.append(_list_item(name, groups[name], connection))
    return {"instrument": instrument_name, "files": items}


def delete_file(root: Path, instrument_name: str, raw_name: object) -> dict[str, Any]:
    instrument = require_instrument(root, instrument_name)
    name = delete_name(raw_name)
    if name is None:
        raise file_not_found(raw_name)
    folder = _folder(root, instrument)
    if not existing_parts(folder, name):
        raise file_not_found(name)
    with import_lock(_data_path(root)):
        parts = existing_parts(folder, name)
        if not parts:
            raise file_not_found(name)
        remove_parts(parts, name)
        prune_empty_folders(folder)
    return {"instrument": instrument_name, "file": name, "deleted": True}


def delete_instrument_uploads(root: Path, data_path: Path, source_folder: str) -> None:
    source = source_path(root)
    folder = source / source_folder
    refuse_link(source)
    refuse_link(folder)
    if not folder.is_dir():
        return
    with import_lock(data_path):
        parts = []
        for year_dir in iter_year_dirs(folder):
            for path in sorted(year_dir.iterdir()):
                if upload_name(path.name) is None:
                    continue
                refuse_link(path)
                if path.is_file():
                    parts.append(path)
        if not parts:
            return
        first_error = None
        for path in parts:
            try:
                path.unlink()
            except OSError as exc:
                if first_error is None:
                    first_error = exc
        prune_empty_folders(folder)
        if first_error is not None:
            raise SlabError(
                "internal_error",
                f"Cannot delete uploaded candle files: {first_error}",
                "Close programs using the files and try again.",
            )


def remove_parts(parts: list[Path], name: str) -> None:
    first_error = None
    for path in parts:
        refuse_link(path)
        try:
            path.unlink()
        except OSError as exc:
            if first_error is None:
                first_error = exc
    if first_error is not None:
        raise SlabError(
            "internal_error",
            f"Cannot delete uploaded file '{name}': {first_error}",
            "Close programs using the file and try again.",
        )


def prune_empty_folders(folder: Path) -> None:
    if not folder.is_dir() or is_link(folder):
        return
    for entry in folder.iterdir():
        if entry.name.startswith("year=") and not is_link(entry) and entry.is_dir():
            try:
                entry.rmdir()
            except OSError:
                pass
    try:
        folder.rmdir()
    except OSError:
        pass


def _folder(root: Path, instrument: Any) -> Path:
    source = source_path(root)
    folder = source / instrument.source_folder
    refuse_link(source)
    refuse_link(folder)
    return folder


def _data_path(root: Path) -> Path:
    return data_path(root)


def _part_bounds(connection: Any, path: Path) -> tuple[int, datetime, datetime]:
    try:
        row = connection.execute(
            "SELECT COUNT(*), MIN(ts), MAX(ts) FROM read_parquet(?)",
            [str(path)],
        ).fetchone()
    except Exception as exc:
        raise SlabError(
            "source_invalid",
            f"Cannot read uploaded file '{path.name}': {exc}",
            SOURCE_HINT,
        ) from exc
    count, low, high = row if row is not None else (None, None, None)
    if (
        not isinstance(count, int)
        or count <= 0
        or not isinstance(low, datetime)
        or not isinstance(high, datetime)
    ):
        raise SlabError(
            "source_invalid",
            f"Uploaded file '{path.name}' has no valid candle period.",
            SOURCE_HINT,
        )
    return count, low, high


def _list_item(name: str, paths: list[Path], connection: Any) -> dict[str, Any]:
    size_bytes = 0
    total = 0
    first = None
    last = None
    error = None
    for path in sorted(paths):
        try:
            size_bytes += path.stat().st_size
        except OSError:
            error = error or "source_invalid"
        try:
            count, low, high = _part_bounds(connection, path)
        except SlabError:
            error = error or "source_invalid"
            continue
        total += count
        if first is None or low < first:
            first = low
        if last is None or high > last:
            last = high
    if error is not None:
        return {
            "file": name,
            "candles": None,
            "first_candle": None,
            "last_candle": None,
            "size_bytes": size_bytes,
            "error": error,
        }
    return {
        "file": name,
        "candles": total,
        "first_candle": first.isoformat(timespec="seconds"),
        "last_candle": last.isoformat(timespec="seconds"),
        "size_bytes": size_bytes,
        "error": None,
    }
