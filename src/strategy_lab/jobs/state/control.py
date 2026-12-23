from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.storage.queue.models import ALLOWED_TRANSITIONS
from strategy_lab.storage.queue.tasks import (
    cancel_running_if_pending,
    change_state,
    get_task,
)


class TaskCancelled(Exception):
    pass


def interrupt_error() -> SlabError:
    return SlabError(
        "worker_interrupted",
        "The worker was interrupted while tasks were running.",
        "Start the worker again and resume the paused or failed tasks.",
    )


def settle_running(
    data_path: Path,
    task_id: int,
    target_state: str,
    *,
    failure_code: str | None = None,
    failure_message: str | None = None,
) -> str | None:
    if target_state not in ALLOWED_TRANSITIONS["running"]:
        raise ValueError(
            f"Transition from 'running' to {target_state!r} is not allowed"
        )
    if change_state(
        data_path,
        task_id,
        "running",
        target_state,
        failure_code=failure_code,
        failure_message=failure_message,
    ):
        return target_state
    if cancel_running_if_pending(data_path, task_id):
        return "cancelled"
    task = get_task(data_path, task_id)
    if task is None:
        return None
    return task.state


def finish_failure(
    data_path: Path,
    task_id: int,
    code: str,
    message: str,
) -> str | None:
    task = get_task(data_path, task_id)
    if task is None or task.state != "running":
        return None
    if task.pending_request == "cancel":
        return settle_running(data_path, task_id, "cancelled")
    return settle_running(
        data_path,
        task_id,
        "failed",
        failure_code=code,
        failure_message=message,
    )


def complete_task(data_path: Path, task_id: int) -> str | None:
    task = get_task(data_path, task_id)
    if task is None or task.state != "running":
        return None
    if task.pending_request == "cancel":
        return settle_running(data_path, task_id, "cancelled")
    return settle_running(data_path, task_id, "done")


def pause_task(data_path: Path, task_id: int) -> str | None:
    task = get_task(data_path, task_id)
    if task is None or task.state != "running":
        return None
    if task.pending_request == "cancel":
        return settle_running(data_path, task_id, "cancelled")
    return settle_running(data_path, task_id, "paused")


def mark_cancelled(data_path: Path, task_id: int) -> str | None:
    task = get_task(data_path, task_id)
    if task is None:
        return None
    if task.state == "cancelled":
        return "cancelled"
    if task.state != "running":
        return None
    return settle_running(data_path, task_id, "cancelled")
