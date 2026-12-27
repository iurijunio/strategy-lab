from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from strategy_lab.jobs.manage.common import (
    existing_data_path,
    require_data_path,
    require_task,
)
from strategy_lab.jobs.state.worker_lock import recover_when_polling
from strategy_lab.storage.queue.models import Round, Task
from strategy_lab.storage.queue.rounds import list_rounds, list_rounds_by_task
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


def _config_value(task: Task, section: str, field: str) -> Any:
    for configuration in (task.click_configuration, task.configuration):
        if not isinstance(configuration, Mapping):
            continue
        part = configuration.get(section)
        if isinstance(part, Mapping) and field in part:
            value = part[field]
            if value is not None:
                return value
    return None


def _timeframes(task: Task) -> list[str] | None:
    value = _config_value(task, "instrument", "timeframes")
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    return None


def _max_tests(task: Task) -> int | None:
    value = _config_value(task, "search", "max_tests_per_round")
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _elapsed_seconds(rounds: list[Round], now: datetime) -> float:
    total = 0.0
    for row in rounds:
        if row.state == "done":
            summary = row.summary
            if summary is not None and summary.get("elapsed_seconds") is not None:
                total += float(summary["elapsed_seconds"])
        elif row.state == "running":
            started = _parse_time(row.started_at)
            if started is not None and now > started:
                total += (now - started).total_seconds()
    return total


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


def _api_task_item(task: Task, rounds: list[Round], now: datetime) -> dict[str, Any]:
    return {
        "id": task.id,
        "type": task.type,
        "strategy": task.strategy,
        "instrument": task.instrument,
        "timeframes": _timeframes(task),
        "state": task.state,
        "pending_request": task.pending_request,
        "run_requested": task.run_requested,
        "created_at": task.created_at,
        "started_at": task.started_at,
        "finished_at": task.finished_at,
        "failure_code": task.failure_code,
        "failure_message": task.failure_message,
        "total_rounds": task.total_rounds,
        **_progress(rounds, task.state),
        "max_tests_per_round": _max_tests(task),
        "elapsed_seconds": _elapsed_seconds(rounds, now),
    }


def _families(task: Task) -> list[dict[str, Any]]:
    timeframes = _timeframes(task)
    if not timeframes:
        return []
    return [
        {
            "timeframe": timeframe,
            "state": "missing",
            "count": None,
            "min_equal_trades": None,
            "failure_code": None,
            "failure_message": None,
        }
        for timeframe in timeframes
    ]


def list_jobs(root: Path, *, for_api: bool = False) -> dict[str, Any]:
    data_path = existing_data_path(root)
    if data_path is None:
        return {"tasks": []}
    recover_when_polling(data_path)
    tasks = list_tasks(data_path)
    now = datetime.now(timezone.utc)
    grouped = list_rounds_by_task(data_path) if tasks else {}
    if for_api:
        return {
            "tasks": [
                _api_task_item(task, grouped.get(task.id, []), now) for task in tasks
            ]
        }
    return {"tasks": [_task_item(task, grouped.get(task.id, [])) for task in tasks]}


def show_job(root: Path, task_id: int, *, for_api: bool = False) -> dict[str, Any]:
    data_path = require_data_path(root, task_id)
    recover_when_polling(data_path)
    task = require_task(data_path, task_id)
    rounds = list_rounds(data_path, task_id)
    if for_api:
        now = datetime.now(timezone.utc)
        return {
            **_api_task_item(task, rounds, now),
            "request": task.request,
            "rounds": [_round_dict(row, task.state) for row in rounds],
            "families": _families(task),
        }
    return {
        "status": "ok",
        **_task_item(task, rounds),
        "rounds": [_round_dict(row, task.state) for row in rounds],
    }
