import math
import time
from pathlib import Path
from typing import Any, Callable

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.common import (
    require_data_path,
    require_task,
    task_state_invalid,
)
from strategy_lab.jobs.prepare.signature import code_signature
from strategy_lab.jobs.state.resume import resume_task
from strategy_lab.jobs.state.worker_lock import recover_before_command
from strategy_lab.storage.queue.models import Task
from strategy_lab.storage.queue.tasks import (
    change_state,
    get_task,
    request_task_action,
)

RETRY_ATTEMPTS = 100
WAIT_STOP_STATES = frozenset({"done", "failed", "cancelled", "paused"})
WAIT_POLL_SECONDS = 0.05
WAIT_NOTICE_SECONDS = 5.0
WAIT_NOTICE = (
    "Task {task_id} is queued and no worker has taken the queue yet."
    " Run 'slab worker' if you have not started it."
)


def _answer(task: Task) -> dict[str, Any]:
    return {
        "status": "ok",
        "id": task.id,
        "state": task.state,
        "pending": task.pending_request is not None,
        "pending_request": task.pending_request,
    }


def pause_job(root: Path, task_id: int) -> dict[str, Any]:
    data_path = require_data_path(root, task_id)
    recover_before_command(data_path)
    for _ in range(RETRY_ATTEMPTS):
        task = require_task(data_path, task_id)
        if task.state == "queued":
            if change_state(data_path, task_id, "queued", "paused"):
                return _answer(require_task(data_path, task_id))
            continue
        if task.state == "running":
            if task.pending_request == "cancel":
                raise SlabError(
                    "task_state_invalid",
                    f"Task {task_id} is 'running' with a cancel already pending; "
                    "pause is not allowed.",
                    "Wait for the cancel to finish or start a new task.",
                    details={"state": "running", "pending_request": "cancel"},
                )
            if request_task_action(data_path, task_id, "pause"):
                return _answer(require_task(data_path, task_id))
            continue
        raise task_state_invalid(
            task_id,
            task.state,
            "pause",
            "Wait for the task to finish, or resume a paused or failed task.",
        )
    current = require_task(data_path, task_id)
    raise task_state_invalid(
        task_id,
        current.state,
        "pause",
        "The task kept changing state; read its state and try again.",
    )


def cancel_job(root: Path, task_id: int) -> dict[str, Any]:
    data_path = require_data_path(root, task_id)
    recover_before_command(data_path)
    for _ in range(RETRY_ATTEMPTS):
        task = require_task(data_path, task_id)
        if task.state == "queued":
            if change_state(data_path, task_id, "queued", "cancelled"):
                return _answer(require_task(data_path, task_id))
            continue
        if task.state == "paused":
            if change_state(data_path, task_id, "paused", "cancelled"):
                return _answer(require_task(data_path, task_id))
            continue
        if task.state == "running":
            if request_task_action(data_path, task_id, "cancel"):
                return _answer(require_task(data_path, task_id))
            continue
        raise task_state_invalid(
            task_id,
            task.state,
            "cancel",
            "Only queued, paused or running tasks can be cancelled.",
        )
    current = require_task(data_path, task_id)
    raise task_state_invalid(
        task_id,
        current.state,
        "cancel",
        "The task kept changing state; read its state and try again.",
    )


def resume_job(root: Path, task_id: int, run_requested: bool = False) -> dict[str, Any]:
    data_path = require_data_path(root, task_id)
    recover_before_command(data_path)
    task = resume_task(
        data_path, task_id, code_signature(), run_requested=run_requested
    )
    return _answer(task)


def wait_job(
    root: Path,
    task_id: int,
    *,
    timeout: float | None = None,
    on_notice: Callable[[str], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    if timeout is not None:
        if not math.isfinite(float(timeout)) or float(timeout) < 0:
            raise SlabError(
                "usage_error",
                "Timeout must be a finite number of seconds, zero or more.",
                "Pass --timeout with a non-negative number of seconds.",
            )
    data_path = require_data_path(root, task_id)
    deadline = None if timeout is None else clock() + float(timeout)
    queued_without_worker_since = None
    noticed = False
    while True:
        _, live = recover_before_command(data_path)
        now = clock()
        task = require_task(data_path, task_id)
        if task.state in WAIT_STOP_STATES:
            return {
                "status": "ok",
                "id": task.id,
                "state": task.state,
                "pending_request": task.pending_request,
                "failure_code": task.failure_code,
                "failure_message": task.failure_message,
            }
        if task.state == "queued" and not live:
            if queued_without_worker_since is None:
                queued_without_worker_since = now
            if not noticed and now - queued_without_worker_since >= WAIT_NOTICE_SECONDS:
                noticed = True
                if on_notice is not None:
                    on_notice(WAIT_NOTICE.format(task_id=task_id))
        else:
            queued_without_worker_since = None
        if deadline is not None and now >= deadline:
            if task.state == "queued" and not live:
                hint = (
                    "No worker has taken the queue yet; start 'slab worker' to run"
                    " queued tasks, or increase --timeout."
                )
            else:
                hint = "Start 'slab worker' to run queued tasks, or increase --timeout."
            raise SlabError(
                "wait_timeout",
                f"Task {task_id} is still '{task.state}' after {float(timeout):g} seconds.",
                hint,
                details={"state": task.state},
            )
        sleep(WAIT_POLL_SECONDS)
