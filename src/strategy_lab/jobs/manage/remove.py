import os
from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.common import (
    require_data_path,
    task_state_invalid,
)
from strategy_lab.jobs.state.folders import (
    remove_pending_task_folders,
    remove_task_folder,
    resolve_task_folder,
)
from strategy_lab.jobs.state.worker_lock import recover_before_command
from strategy_lab.storage.queue.task_refs import task_result_folder
from strategy_lab.storage.queue.errors import task_not_found
from strategy_lab.storage.queue.tasks import delete_task_unless_running


def delete_job(root: Path, task_id: int) -> dict[str, Any]:
    data_path = require_data_path(root, task_id)
    recover_before_command(data_path)
    exists, result_folder = task_result_folder(data_path, task_id)
    if not exists:
        raise task_not_found(task_id)
    outcome = delete_task_unless_running(data_path, task_id)
    if outcome is None:
        raise task_not_found(task_id)
    if outcome == "join_running":
        raise SlabError(
            "task_state_invalid",
            f"Task {task_id} has a running family join; delete is not allowed.",
            "Wait for the family join to finish before deleting the task.",
            details={"state": "join_running"},
        )
    if outcome != "deleted":
        raise task_state_invalid(
            task_id,
            outcome,
            "delete",
            "Cancel the task or wait for it to finish before deleting it.",
        )
    folder_removed = remove_task_folder(data_path, task_id, result_folder)
    remove_pending_task_folders(data_path)
    if not folder_removed and result_folder is not None:
        target = resolve_task_folder(data_path, task_id, result_folder)
        if target is not None and not os.path.lexists(target):
            folder_removed = True
    return {
        "status": "ok",
        "id": task_id,
        "deleted": True,
        "folder_removed": folder_removed,
        "attempts_kept": True,
    }
