from datetime import date
import os
from pathlib import Path, PurePosixPath
import re
import stat
import time

from strategy_lab.platform.links import is_link

SEARCHES_FOLDER = "searches"
FOLDER_CREATE_ATTEMPTS = 10
FOLDER_CREATE_RETRY_SECONDS = 0.01
_NAME = re.compile(r"[a-z0-9_]+")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ID = re.compile(r"[0-9]{4,}")


def _valid_name(value: object) -> bool:
    return isinstance(value, str) and _NAME.fullmatch(value) is not None


def _canonical_id(task_id: int) -> str:
    if type(task_id) is not int or task_id < 1:
        raise ValueError("task id must be a positive integer")
    return f"{task_id:04d}"


def _valid_date(value: object) -> bool:
    if not isinstance(value, str) or _DATE.fullmatch(value) is None:
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def result_folder_path(instrument: str, strategy: str, task_id: int, day: str) -> str:
    if not _valid_name(instrument):
        raise ValueError("invalid instrument name for result folder")
    if not _valid_name(strategy):
        raise ValueError("invalid strategy name for result folder")
    if not _valid_date(day):
        raise ValueError("invalid start date for result folder")
    return f"{SEARCHES_FOLDER}/{instrument}/{strategy}/{_canonical_id(task_id)}_{day}"


def resolve_task_folder(
    data_path: Path, task_id: int, result_folder: str | None
) -> Path | None:
    if type(task_id) is not int or task_id < 1:
        return None
    if not isinstance(result_folder, str) or not result_folder:
        return None
    if "\\" in result_folder or "\0" in result_folder:
        return None
    if result_folder.endswith("/"):
        return None
    path = PurePosixPath(result_folder)
    if path.is_absolute():
        return None
    parts = path.parts
    if len(parts) != 4:
        return None
    searches, instrument, strategy, task_folder = parts
    if (
        searches != SEARCHES_FOLDER
        or not _valid_name(instrument)
        or not _valid_name(strategy)
    ):
        return None
    prefix = f"{_canonical_id(task_id)}_"
    if not task_folder.startswith(prefix):
        return None
    day = task_folder[len(prefix) :]
    if not _valid_date(day):
        return None
    if result_folder != "/".join(parts):
        return None
    base = Path(data_path)
    current = base
    for part in parts[:-1]:
        current = current / part
        try:
            mode = os.lstat(current).st_mode
        except OSError:
            continue
        if is_link(current) or not stat.S_ISDIR(mode):
            return None
    return base / result_folder


def _create_task_folder_parts(base: Path, result_folder: str) -> None:
    current = base
    for part in PurePosixPath(result_folder).parts:
        current = current / part
        if not os.path.lexists(current):
            try:
                current.mkdir()
            except FileExistsError:
                pass
        if is_link(current) or not current.is_dir():
            raise OSError(f"task folder is not a plain directory: {current}")


def ensure_task_folder(
    data_path: Path, task_id: int, result_folder: str | None
) -> Path:
    target = resolve_task_folder(data_path, task_id, result_folder)
    if target is None:
        raise ValueError("invalid task result folder")
    base = Path(data_path)
    for attempt in range(FOLDER_CREATE_ATTEMPTS):
        try:
            _create_task_folder_parts(base, result_folder)
            return target
        except OSError:
            if attempt + 1 >= FOLDER_CREATE_ATTEMPTS:
                raise
            time.sleep(FOLDER_CREATE_RETRY_SECONDS)
