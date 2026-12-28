from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
import threading

from strategy_lab.errors import SlabError
from strategy_lab.jobs.state.folders import resolve_task_folder
from strategy_lab.mining.families.family_file import (
    family_file_path,
    read_family_file,
)
from strategy_lab.platform.links import is_link
from strategy_lab.storage.queue.family_joins import list_family_joins

PUBLIC_FAMILY_FIELDS = (
    "id",
    "timeframe",
    "rounds",
    "directions",
    "stop_types",
    "target_types",
    "exit_modes",
    "lines",
    "best_fr",
    "median_fr",
    "ranges_to_test",
    "windows",
    "weekday_groups",
)
MAX_CACHED_FILES = 4
READ_ATTEMPTS = 3
_LOCK = threading.RLock()
_CACHE: OrderedDict[tuple[str, str], "FamilyFileEntry"] = OrderedDict()


@dataclass(slots=True)
class FamilyFileEntry:
    timeframe: str
    updated_at: str | None
    identity: tuple[str, int, int]
    families: tuple[dict, ...]
    line_ids: tuple[tuple[str, ...], ...]
    cover_ids: tuple[str, ...]
    line_map: dict[str, str]


def _file_identity(path: Path) -> tuple[str, int, int] | None:
    try:
        info = path.stat()
    except OSError:
        return None
    return str(path), int(info.st_size), int(info.st_mtime_ns)


def _join_row(data_path: Path, task_id: int, timeframe: str):
    for row in list_family_joins(data_path, task_id):
        if row.timeframe == timeframe:
            return row
    return None


def _same_ready(data_path: Path, task_id: int, timeframe: str, row) -> bool:
    current = _join_row(data_path, task_id, timeframe)
    return (
        current is not None
        and current.state == "ready"
        and current.updated_at == row.updated_at
    )


def _missing_folder(task_id: int, timeframe: str) -> SlabError:
    return SlabError(
        "family_file_not_found",
        f"Family file for timeframe '{timeframe}' of task {task_id} was not found.",
        "Run the family join again.",
    )


def _entry_from_document(timeframe, updated_at, identity, document):
    families = []
    line_ids = []
    cover_ids = []
    line_map = {}
    for family in document["families"]:
        families.append({name: family[name] for name in PUBLIC_FAMILY_FIELDS})
        ids = tuple(family["line_ids"])
        line_ids.append(ids)
        cover_ids.append(family["cover_line_id"])
        for line_id in ids:
            line_map[line_id] = family["id"]
    return FamilyFileEntry(
        timeframe=timeframe,
        updated_at=updated_at,
        identity=identity,
        families=tuple(families),
        line_ids=tuple(line_ids),
        cover_ids=tuple(cover_ids),
        line_map=line_map,
    )


def _folder_for(data_path: Path, task) -> Path | None:
    folder = resolve_task_folder(data_path, task.id, task.result_folder)
    if folder is None or is_link(folder):
        return None
    return folder


def load_ready_document(data_path: Path, task, timeframe: str):
    for _ in range(READ_ATTEMPTS):
        row = _join_row(data_path, task.id, timeframe)
        if row is None or row.state != "ready":
            return None
        folder = _folder_for(data_path, task)
        if folder is None:
            raise _missing_folder(task.id, timeframe)
        try:
            path = family_file_path(folder, timeframe)
        except ValueError:
            raise _missing_folder(task.id, timeframe) from None
        identity = _file_identity(path)
        key = (str(Path(folder).absolute()), timeframe)
        cached = None
        if identity is not None:
            with _LOCK:
                entry = _CACHE.get(key)
                if (
                    entry is not None
                    and entry.updated_at == row.updated_at
                    and entry.identity == identity
                ):
                    _CACHE.move_to_end(key)
                    cached = entry
        if cached is not None:
            after = _file_identity(path)
            if _same_ready(data_path, task.id, timeframe, row) and after == identity:
                return cached
            continue
        try:
            document = read_family_file(folder, timeframe)
        except SlabError:
            if _same_ready(data_path, task.id, timeframe, row):
                raise
            continue
        after = _file_identity(path)
        if (
            identity is None
            or after != identity
            or not _same_ready(data_path, task.id, timeframe, row)
        ):
            continue
        entry = _entry_from_document(
            timeframe,
            row.updated_at,
            identity,
            document,
        )
        with _LOCK:
            _CACHE[key] = entry
            _CACHE.move_to_end(key)
            while len(_CACHE) > MAX_CACHED_FILES:
                _CACHE.popitem(last=False)
        return entry
    return None


def join_rows_by_timeframe(data_path: Path, task_id: int):
    return {row.timeframe: row for row in list_family_joins(data_path, task_id)}


def attach_family_ids(data_path: Path, task, lines) -> None:
    if not lines:
        return
    rows = join_rows_by_timeframe(data_path, task.id)
    ready = {timeframe for timeframe, row in rows.items() if row.state == "ready"}
    entries = {}
    for line in lines:
        family_id = None
        timeframe = line.get("timeframe")
        if line.get("to_scan") and timeframe in ready:
            if timeframe not in entries:
                entries[timeframe] = load_ready_document(data_path, task, timeframe)
            entry = entries[timeframe]
            if entry is not None:
                family_id = entry.line_map.get(line.get("id"))
        line["family_id"] = family_id
