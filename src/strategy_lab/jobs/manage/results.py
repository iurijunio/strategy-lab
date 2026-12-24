import os
from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.common import require_data_path, require_task
from strategy_lab.jobs.state.folders import resolve_task_folder
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.platform.links import is_link
from strategy_lab.mining.files.round_decode import (
    MEMORY_ERRORS,
    query_memory_error,
)
from strategy_lab.mining.files.results_export import (
    export_results_csv,
    validate_export_target,
)
from strategy_lab.mining.files.results_reader import (
    count_results,
    fetch_results_page,
    load_round_into_results,
    open_results_connection,
)
from strategy_lab.storage.queue.rounds import list_rounds


def _check_page(page: int, page_size: int) -> None:
    if int(page) < 1 or int(page_size) < 1:
        raise SlabError(
            "usage_error",
            "Page and page size must be one or more.",
            "Pass --page and --page-size with integers of one or more.",
        )


def _select_rounds(
    data_path: Path,
    task_id: int,
    round_number: int | None,
):
    task = require_task(data_path, task_id)
    rows = list_rounds(data_path, task_id)
    finished = [row for row in rows if row.state == "done"]
    if round_number is None:
        return task, rows, finished, finished
    if int(round_number) < 1:
        raise SlabError(
            "usage_error",
            "Round number must be one or more.",
            "Pass --round with a round number of one or more.",
        )
    selected = next(
        (row for row in finished if row.round_number == int(round_number)), None
    )
    if selected is None:
        current = next(
            (row for row in rows if row.round_number == int(round_number)), None
        )
        details = {"round": int(round_number)}
        if current is not None:
            details["state"] = current.state
        raise SlabError(
            "round_not_finished",
            f"Round {int(round_number)} of task {task_id} is not finished.",
            "Wait for the round to finish or omit --round.",
            details=details,
        )
    return task, rows, finished, [selected]


def _load_rounds(connection, data_path: Path, task, selected) -> None:
    folder = resolve_task_folder(data_path, task.id, task.result_folder)
    for row in selected:
        if folder is None or is_link(folder):
            raise SlabError(
                "round_file_not_found",
                f"Round {row.round_number} ({row.round_key}) of task"
                f" {task.id} has no result folder.",
                "Run the round again or start a new task.",
                details={
                    "round": row.round_number,
                    "round_key": row.round_key,
                },
            )
        try:
            round_paths(folder, row.round_key)
        except ValueError:
            raise SlabError(
                "round_file_not_found",
                f"Round {row.round_number} ({row.round_key}) of task"
                f" {task.id} has an invalid round key or folder.",
                "Run the round again or start a new task.",
                details={
                    "round": row.round_number,
                    "round_key": row.round_key,
                },
            ) from None
        try:
            load_round_into_results(connection, folder, row.round_number, row.round_key)
        except ValueError:
            raise SlabError(
                "round_file_not_found",
                f"Round {row.round_number} ({row.round_key}) of task"
                f" {task.id} has an invalid round key or folder.",
                "Run the round again or start a new task.",
                details={
                    "round": row.round_number,
                    "round_key": row.round_key,
                },
            ) from None


def search_results(
    root: Path,
    task_id: int,
    *,
    round_number: int | None = None,
    sweep_only: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    _check_page(page, page_size)
    data_path = require_data_path(root, task_id)
    task, rows, finished, selected = _select_rounds(data_path, task_id, round_number)
    try:
        with open_results_connection() as connection:
            _load_rounds(connection, data_path, task, selected)
            total = count_results(connection, sweep_only=sweep_only)
            offset = (int(page) - 1) * int(page_size)
            lines = fetch_results_page(
                connection,
                sweep_only=sweep_only,
                limit=int(page_size),
                offset=offset,
            )
    except SlabError:
        raise
    except MEMORY_ERRORS:
        raise query_memory_error(
            f"The results query for task {task.id} ran out of memory."
        ) from None
    total_pages = (total + int(page_size) - 1) // int(page_size) if total else 0
    return {
        "status": "ok",
        "task_id": task.id,
        "strategy": task.strategy,
        "instrument": task.instrument,
        "rounds_finished": len(finished),
        "rounds_total": task.total_rounds,
        "round": None if round_number is None else int(round_number),
        "sweep_only": bool(sweep_only),
        "total_lines": total,
        "page": int(page),
        "page_size": int(page_size),
        "total_pages": total_pages,
        "lines": lines,
    }


def export_search_results(
    root: Path,
    task_id: int,
    target: Path | str,
    *,
    round_number: int | None = None,
    sweep_only: bool = False,
    replace: bool = False,
) -> dict[str, Any]:
    data_path = require_data_path(root, task_id)
    task, rows, finished, selected = _select_rounds(data_path, task_id, round_number)
    path = Path(target)
    exists_before = validate_export_target(path, data_path, replace=replace)
    try:
        with open_results_connection() as connection:
            _load_rounds(connection, data_path, task, selected)
            exported = export_results_csv(
                connection,
                path,
                sweep_only=sweep_only,
            )
    except SlabError:
        raise
    except MEMORY_ERRORS:
        raise query_memory_error(
            f"The results export for task {task.id} ran out of memory."
        ) from None
    return {
        "status": "ok",
        "task_id": task.id,
        "strategy": task.strategy,
        "instrument": task.instrument,
        "file": str(path),
        "lines": exported,
        "round": None if round_number is None else int(round_number),
        "sweep_only": bool(sweep_only),
        "replaced": bool(exists_before and replace),
        "rounds_finished": len(finished),
        "rounds_total": task.total_rounds,
    }
