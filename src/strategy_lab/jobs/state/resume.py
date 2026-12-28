from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.storage.queue.errors import task_not_found
from strategy_lab.storage.queue.models import Task
from strategy_lab.storage.queue.tasks import change_state, get_task


def resume_task(
    data_path: Path,
    task_id: int,
    code_signature: str,
    run_requested: bool = False,
) -> Task:
    task = get_task(data_path, task_id)
    if task is None:
        raise task_not_found(task_id)
    if task.code_signature is not None and task.code_signature != code_signature:
        raise SlabError(
            "code_changed",
            f"Task {task_id} started with a different code version.",
            "Start a new task; only tasks started with the current code can be resumed.",
        )
    if task.state not in ("paused", "failed"):
        raise SlabError(
            "task_state_invalid",
            f"Task {task_id} is '{task.state}'; only paused or failed tasks can be resumed.",
            "Wait for the task to finish, pause it first or create a new task.",
        )
    if not change_state(
        data_path, task_id, task.state, "queued", run_requested=run_requested
    ):
        raise SlabError(
            "task_state_invalid",
            f"Task {task_id} changed state and could not be resumed.",
            "Read the task state again and retry if it is paused or failed.",
        )
    updated = get_task(data_path, task_id)
    if updated is None:
        raise task_not_found(task_id)
    return updated
