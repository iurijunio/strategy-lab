import os
from pathlib import Path

from strategy_lab.mining.files.result_folder import resolve_task_folder
from strategy_lab.platform.links import is_link, remove_path
from strategy_lab.storage.database import DATABASE_FILENAME
from strategy_lab.storage.queue.tasks import (
    clear_pending_folder_task,
    pending_task_folders,
)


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
    for task_id, result_folder in pending_task_folders(base):
        target = resolve_task_folder(base, task_id, result_folder)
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
