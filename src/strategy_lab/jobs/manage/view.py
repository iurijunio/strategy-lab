from pathlib import Path
from typing import Any

from strategy_lab.jobs.manage.common import (
    existing_data_path,
    require_data_path,
    require_task,
)
from strategy_lab.jobs.state.worker_lock import recover_before_command
from strategy_lab.storage.queue.models import Round, Task
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import list_tasks


def _round_dict(row: Round, task_state: str) -> dict[str, Any]:
    summary = row.summary
    state = row.state
    if task_state != "running" and state == "running":
        state = "interrupted"
    return {
        "round_number": row.round_number,
        "round_key": row.round_key,
        "state": state,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "tests": None if summary is None else summary.get("tests"),
        "find_count": None if summary is None else summary.get("find_count"),
        "end_reason": None if summary is None else summary.get("end_reason"),
        "elapsed_seconds": (
            None if summary is None else summary.get("elapsed_seconds")
        ),
        "summary": summary,
    }


def _progress(rounds: list[Round], task_state: str) -> dict[str, Any]:
    done = sum(1 for row in rounds if row.state == "done")
    if task_state != "running":
        return {
            "rounds_done": done,
            "current_round": None,
            "current_tests": None,
            "find_count": None,
        }
    running = next((row for row in rounds if row.state == "running"), None)
    summary = None if running is None else running.summary
    return {
        "rounds_done": done,
        "current_round": None if running is None else running.round_number,
        "current_tests": 0
        if summary is None or summary.get("tests") is None
        else int(summary["tests"]),
        "find_count": 0
        if summary is None or summary.get("find_count") is None
        else int(summary["find_count"]),
    }


def _task_item(task: Task, rounds: list[Round]) -> dict[str, Any]:
    return {
        "id": task.id,
        "type": task.type,
        "strategy": task.strategy,
        "instrument": task.instrument,
        "state": task.state,
        "pending_request": task.pending_request,
        "created_at": task.created_at,
        "started_at": task.started_at,
        "finished_at": task.finished_at,
        "failure_code": task.failure_code,
        "failure_message": task.failure_message,
        "total_rounds": task.total_rounds,
        "result_folder": task.result_folder,
        **_progress(rounds, task.state),
    }


def list_jobs(root: Path) -> dict[str, Any]:
    data_path = existing_data_path(root)
    if data_path is None:
        return {"tasks": []}
    recover_before_command(data_path)
    tasks = []
    for task in list_tasks(data_path):
        rounds = list_rounds(data_path, task.id)
        tasks.append(_task_item(task, rounds))
    return {"tasks": tasks}


def show_job(root: Path, task_id: int) -> dict[str, Any]:
    data_path = require_data_path(root, task_id)
    recover_before_command(data_path)
    task = require_task(data_path, task_id)
    rounds = list_rounds(data_path, task_id)
    return {
        "status": "ok",
        **_task_item(task, rounds),
        "rounds": [_round_dict(row, task.state) for row in rounds],
    }
