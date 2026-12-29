from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
import tempfile
import threading

from strategy_lab.errors import SlabError
from strategy_lab.mining.files.results_reader import configure_results_connection
from strategy_lab.mining.files.results_sql import load_round_into_results
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.platform.links import is_link
from trading_core.candles.duckdb_session import open_file

MAX_CACHED_SEARCHES = 2
MAX_CACHED_LINES = 200_000
CACHE_MEMORY_LIMIT = "64MB"
_LOCK = threading.RLock()
_ENTRIES: OrderedDict[tuple[str, int, str], "_Entry"] = OrderedDict()


@dataclass(slots=True)
class _Entry:
    temp: tempfile.TemporaryDirectory
    connection: object
    rounds: dict[int, tuple[str, tuple | None, int]] = field(default_factory=dict)
    lines: int = 0

    def close(self) -> None:
        try:
            self.connection.close()
        except Exception:
            pass
        try:
            self.temp.cleanup()
        except Exception:
            pass


def _new_entry() -> _Entry:
    temp = tempfile.TemporaryDirectory(prefix="slab-duckdb-")
    connection = None
    try:
        database = Path(temp.name) / "results.duckdb"
        connection = open_file(database, temp.name)
        configure_results_connection(connection, memory_limit=CACHE_MEMORY_LIMIT)
    except BaseException:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
        temp.cleanup()
        raise
    return _Entry(temp=temp, connection=connection)


def _drop_locked(key: tuple[str, int, str]) -> None:
    entry = _ENTRIES.pop(key, None)
    if entry is not None:
        entry.close()


def _file_identity(path: Path) -> tuple[str, int, int] | None:
    try:
        info = Path(path).stat()
    except OSError:
        return None
    return str(path), int(info.st_size), int(info.st_mtime_ns)


def _identity(regions_path: Path, lines_path: Path) -> tuple | None:
    regions = _file_identity(regions_path)
    lines = _file_identity(lines_path)
    if regions is None or lines is None:
        return None
    return regions, lines


def _evict_locked(keep_key: tuple[str, int, str]) -> None:
    while len(_ENTRIES) > MAX_CACHED_SEARCHES:
        victim = next(key for key in _ENTRIES if key != keep_key)
        _drop_locked(victim)
    while (
        len(_ENTRIES) > 1
        and sum(entry.lines for entry in _ENTRIES.values()) > MAX_CACHED_LINES
    ):
        victim = next(key for key in _ENTRIES if key != keep_key)
        _drop_locked(victim)


def _round_file_not_found(task_id, number, round_key, reason):
    return SlabError(
        "round_file_not_found",
        f"Round {number} ({round_key}) of task {task_id} has {reason}.",
        "Run the round again or start a new task.",
        details={"round": number, "round_key": round_key},
    )


def _round_specs(folder, task_id, rows):
    specs = []
    for number, round_key in rows:
        if folder is None or is_link(folder):
            raise _round_file_not_found(task_id, number, round_key, "no result folder")
        try:
            regions_path, lines_path = round_paths(folder, round_key)
        except ValueError:
            raise _round_file_not_found(
                task_id, number, round_key, "an invalid round key or folder"
            ) from None
        specs.append((int(number), round_key, regions_path, lines_path))
    return specs


@contextmanager
def cached_results_connection(
    data_path: Path, task_id: int, folder, rows, wanted_rows=None
):
    with _LOCK:
        key = (str(Path(data_path).absolute()), int(task_id), str(folder))
        existing = {int(number) for number, _ in rows}
        load_rows = rows if wanted_rows is None else wanted_rows
        specs = _round_specs(folder, int(task_id), load_rows)
        entry = _ENTRIES.get(key)
        created = entry is None
        try:
            if entry is None:
                entry = _new_entry()
                _ENTRIES[key] = entry
            else:
                _ENTRIES.move_to_end(key)
            for number in list(entry.rounds):
                if number not in existing:
                    entry.connection.execute(
                        "DELETE FROM results WHERE round_number = ?", [number]
                    )
                    old = entry.rounds.pop(number)
                    entry.lines -= old[2]
            for number, round_key, regions_path, lines_path in specs:
                identity = _identity(regions_path, lines_path)
                stored = entry.rounds.get(number)
                if stored is not None:
                    if (
                        stored[0] == round_key
                        and stored[1] == identity
                        and identity is not None
                    ):
                        continue
                    entry.connection.execute(
                        "DELETE FROM results WHERE round_number = ?", [number]
                    )
                    entry.rounds.pop(number)
                    entry.lines -= stored[2]
                try:
                    inserted = load_round_into_results(
                        entry.connection, folder, number, round_key
                    )
                except BaseException:
                    entry.connection.execute(
                        "DELETE FROM results WHERE round_number = ?", [number]
                    )
                    entry.rounds.pop(number, None)
                    raise
                stored_identity = _identity(regions_path, lines_path)
                entry.rounds[number] = (round_key, stored_identity, int(inserted))
                entry.lines += int(inserted)
            _evict_locked(key)
        except BaseException:
            if created:
                _drop_locked(key)
            raise
        yield entry.connection
