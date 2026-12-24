import os
from pathlib import Path, PurePosixPath

from strategy_lab.platform.links import is_link, remove_path
from strategy_lab.storage.database import DATABASE_FILENAME
from strategy_lab.storage.queue.tasks import (
    clear_pending_folder_task,
    pending_folder_task_ids,
)

TASKS_FOLDER = "tasks"


def resolve_task_folder(
    data_path: Path, task_id: int, result_folder: str | None
) -> Path | None:
    if not isinstance(result_folder, str) or not result_folder:
        return None
    if "\\" in result_folder:
        return None
    path = PurePosixPath(result_folder)
    if path.is_absolute() or path.parts != (TASKS_FOLDER, str(int(task_id))):
        return None
    base = Path(data_path)
    tasks_dir = base / TASKS_FOLDER
    if os.path.lexists(tasks_dir) and (is_link(tasks_dir) or not tasks_dir.is_dir()):
        return None
    return tasks_dir / str(int(task_id))


def _remove_target(target: Path) -> bool:
    if not os.path.lexists(target):
        return True
    if is_link(target):
        try:
            target.unlink()
        except OSError:
            return False
        return not os.path.lexists(target)
    if not target.is_dir():
        return False
    try:
        remove_path(target)
    except OSError:
        return False
    return not os.path.lexists(target)


def remove_task_folder(
    data_path: Path, task_id: int, result_folder: str | None
) -> bool:
    if result_folder is None:
        return True
    target = resolve_task_folder(data_path, task_id, result_folder)
    if target is None:
        return False
    return _remove_target(target)


def remove_pending_task_folders(data_path: Path) -> tuple[Path, ...]:
    base = Path(data_path)
    if not (base / DATABASE_FILENAME).is_file():
        return ()
    removed: list[Path] = []
    for task_id in pending_folder_task_ids(base):
        target = resolve_task_folder(base, task_id, f"{TASKS_FOLDER}/{task_id}")
        if target is None:
            continue
        if not os.path.lexists(target):
            clear_pending_folder_task(base, task_id)
            continue
        if _remove_target(target):
            if os.path.lexists(target):
                continue
            removed.append(target)
            clear_pending_folder_task(base, task_id)
    return tuple(removed)
