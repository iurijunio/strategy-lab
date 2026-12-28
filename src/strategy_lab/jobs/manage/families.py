from collections.abc import Mapping
from pathlib import Path
from typing import Any

from strategy_lab import strategies as strategy_registry
from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.common import (
    require_data_path,
    require_task,
    task_state_invalid,
)
from strategy_lab.jobs.prepare.configuration import configuration_models
from strategy_lab.jobs.state.worker_lock import recover_before_command
from strategy_lab.mining.planning.build import build_search_plan
from strategy_lab.storage.queue.family_joins import (
    list_family_joins,
    requeue_family_joins,
)
from strategy_lab.storage.queue.models import Task
from strategy_lab.storage.queue.rounds import list_rounds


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


def task_timeframes(task: Task) -> list[str] | None:
    value = _config_value(task, "instrument", "timeframes")
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    return None


def _item(timeframe: str, row) -> dict[str, Any]:
    if row is None:
        return {
            "timeframe": timeframe,
            "state": "missing",
            "count": None,
            "min_equal_trades": None,
            "failure_code": None,
            "failure_message": None,
        }
    if row.state == "ready":
        return {
            "timeframe": timeframe,
            "state": "ready",
            "count": row.family_count,
            "min_equal_trades": row.min_equal_trades,
            "failure_code": None,
            "failure_message": None,
        }
    failed = row.state == "failed"
    return {
        "timeframe": timeframe,
        "state": row.state,
        "count": None,
        "min_equal_trades": None,
        "failure_code": row.failure_code if failed else None,
        "failure_message": row.failure_message if failed else None,
    }


def family_items(data_path: Path, task: Task) -> list[dict[str, Any]]:
    timeframes = task_timeframes(task)
    rows = {row.timeframe: row for row in list_family_joins(data_path, task.id)}
    if not timeframes:
        timeframes = list(rows)
    return [_item(timeframe, rows.get(timeframe)) for timeframe in timeframes]


def _plan_numbers_by_timeframe(task: Task) -> dict[str, list[int]]:
    if not isinstance(task.configuration, Mapping):
        return {}
    models = configuration_models(task.configuration)
    declaration = strategy_registry.get_declaration(task.strategy)
    plan = build_search_plan(
        task.strategy,
        task.instrument,
        declaration,
        models.strategy_config,
        models.search,
        models.sheet,
        lambda section, field: "",
    )
    grouped: dict[str, list[int]] = {}
    for number, item in enumerate(plan.rounds, start=1):
        grouped.setdefault(item.timeframe, []).append(number)
    return grouped


def _completed_timeframes(data_path: Path, task: Task) -> list[str]:
    grouped = _plan_numbers_by_timeframe(task)
    if not grouped:
        return []
    done = {
        row.round_number
        for row in list_rounds(data_path, task.id)
        if row.state == "done"
    }
    timeframes = task_timeframes(task) or list(grouped)
    return [
        timeframe
        for timeframe in timeframes
        if timeframe in grouped and all(number in done for number in grouped[timeframe])
    ]


def _redo_refused(task_id: int, state: str) -> SlabError:
    if state.startswith("join_"):
        join_state = state[len("join_") :]
        return SlabError(
            "task_state_invalid",
            f"Task {task_id} has a family join in state '{join_state}'; "
            "redoing families is not allowed.",
            "Wait for the family join to finish before redoing families.",
            details={"state": state},
        )
    return task_state_invalid(
        task_id,
        state,
        "redoing families",
        "Wait for the task or its family joins to finish before redoing families.",
    )


def redo_families(root: Path, task_id: int) -> dict[str, Any]:
    data_path = require_data_path(root, task_id)
    recover_before_command(data_path)
    task = require_task(data_path, task_id)
    if task.state in ("queued", "running"):
        raise _redo_refused(task_id, task.state)
    timeframes = _completed_timeframes(data_path, task)
    if not timeframes:
        raise SlabError(
            "task_state_invalid",
            f"Task {task_id} has no finished timeframe to redo.",
            "Wait for at least one timeframe to finish before redoing families.",
            details={"state": task.state},
        )
    limit = float(load_config(root, "search").model.family_min_equal_trades)
    outcome = requeue_family_joins(
        data_path,
        task_id,
        timeframes,
        min_equal_trades=limit,
    )
    if outcome != "queued":
        raise _redo_refused(task_id, outcome)
    refreshed = require_task(data_path, task_id)
    return {
        "id": refreshed.id,
        "families": family_items(data_path, refreshed),
    }
