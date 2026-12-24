from pathlib import Path

from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.platform.data_path import prepare_data_path, resolve_data_path
from strategy_lab.storage.database import DATABASE_FILENAME
from strategy_lab.storage.queue.errors import task_not_found
from strategy_lab.storage.queue.models import Task
from strategy_lab.storage.queue.tasks import get_task


def data_path_for(root: Path, *, create: bool) -> Path:
    device = load_config(root, "device").model
    resolved = resolve_data_path(Path(root).absolute(), device.data_path)
    if create:
        return prepare_data_path(resolved)
    return resolved


def existing_data_path(root: Path) -> Path | None:
    resolved = data_path_for(root, create=False)
    if not (resolved / DATABASE_FILENAME).is_file():
        return None
    return prepare_data_path(resolved)


def require_data_path(root: Path, task_id: int) -> Path:
    data_path = existing_data_path(root)
    if data_path is None:
        raise task_not_found(task_id)
    return data_path


def require_task(data_path: Path, task_id: int) -> Task:
    task = get_task(data_path, task_id)
    if task is None:
        raise task_not_found(task_id)
    return task


def task_state_invalid(task_id: int, state: str, action: str, hint: str) -> SlabError:
    return SlabError(
        "task_state_invalid",
        f"Task {task_id} is '{state}'; {action} is not allowed in this state.",
        hint,
        details={"state": state},
    )
