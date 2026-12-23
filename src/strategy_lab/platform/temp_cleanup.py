import os
import tempfile
import time
from pathlib import Path

from strategy_lab.platform.links import is_link, remove_path
from trading_core.candles.duckdb_session import DUCKDB_TEMP_PREFIX

MAX_AGE_SECONDS = 7 * 24 * 60 * 60


def system_temp_dir() -> Path:
    return Path(tempfile.gettempdir())


def _last_change(path: Path, cutoff: float) -> float:
    try:
        newest = os.lstat(path).st_mtime
    except OSError:
        return cutoff
    if is_link(path):
        return float("-inf")
    if newest >= cutoff:
        return newest
    try:
        is_directory = path.is_dir()
    except OSError:
        return cutoff
    if not is_directory:
        return newest
    try:
        children = list(path.iterdir())
    except OSError:
        return cutoff
    for child in children:
        newest = max(newest, _last_change(child, cutoff))
        if newest >= cutoff:
            return newest
    return newest


def remove_stale_duckdb_folders(
    temp_root: Path | None = None, *, now: float | None = None
) -> tuple[Path, ...]:
    root = Path(temp_root) if temp_root is not None else system_temp_dir()
    current = time.time() if now is None else float(now)
    cutoff = current - MAX_AGE_SECONDS
    try:
        entries = list(root.iterdir())
    except OSError:
        return ()
    removed = []
    for entry in entries:
        if not entry.name.startswith(DUCKDB_TEMP_PREFIX):
            continue
        try:
            if is_link(entry) or not entry.is_dir():
                continue
        except OSError:
            continue
        if _last_change(entry, cutoff) >= cutoff:
            continue
        try:
            remove_path(entry)
        except OSError:
            continue
        if not os.path.lexists(entry):
            removed.append(entry)
    return tuple(removed)
