from pathlib import Path
from typing import Any

from strategy_lab.jobs.worker.runtime import TaskRuntime
from strategy_lab.storage.queue.tasks import get_task


def recovered_entries(data_path: Path, task_ids: list[int]) -> list[dict[str, Any]]:
    entries = []
    for task_id in task_ids:
        task = get_task(data_path, task_id)
        if task is None:
            continue
        entries.append(
            {
                "id": task.id,
                "state": task.state,
                "failure_code": task.failure_code,
            }
        )
    return entries


def merge_runtimes(
    target: dict[int, TaskRuntime],
    incoming: dict[int, TaskRuntime],
) -> None:
    for task_id, runtime in incoming.items():
        existing = target.get(task_id)
        if existing is not None:
            with runtime.lock:
                runtime.warnings = existing.warning_entries() + runtime.warnings
        target[task_id] = runtime


def build_answer(
    data_path: Path,
    runtimes: dict[int, TaskRuntime],
) -> dict[str, Any]:
    tasks = []
    warnings = []
    for task_id in sorted(runtimes):
        task = get_task(data_path, task_id)
        if task is None:
            tasks.append(
                {
                    "id": task_id,
                    "state": "deleted",
                    "failure_code": None,
                    "failure_message": None,
                }
            )
        else:
            tasks.append(
                {
                    "id": task.id,
                    "state": task.state,
                    "failure_code": task.failure_code,
                    "failure_message": task.failure_message,
                }
            )
        for code, message in runtimes[task_id].warning_entries():
            warnings.append({"task_id": task_id, "code": code, "message": message})
    return {"status": "ok", "tasks": tasks, "warnings": warnings}
