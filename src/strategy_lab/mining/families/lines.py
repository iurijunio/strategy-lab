from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.mining.files.line_reader import read_round_lines
from strategy_lab.mining.files.result_folder import resolve_task_folder
from strategy_lab.mining.files.round_files import parse_round_key
from strategy_lab.platform.links import is_link
from strategy_lab.storage.queue.rounds import list_rounds

def _check(stop_check):
    if stop_check is not None:
        stop_check()

def task_folder(data_path, task):
    folder = resolve_task_folder(data_path, task.id, task.result_folder)
    if folder is None or is_link(folder):
        raise SlabError(
            "round_file_not_found",
            f"Task {task.id} has no valid result folder for families.",
            "Run the search again or use an existing task.",
        )
    return folder

def timeframe_rounds(data_path, task_id, timeframe):
    rounds = list_rounds(data_path, task_id)
    selected = []
    for row in rounds:
        try:
            key_timeframe = parse_round_key(row.round_key)[0]
        except ValueError:
            continue
        if key_timeframe == timeframe:
            selected.append(row)
    if not selected:
        raise SlabError(
            "usage_error",
            f"Task {task_id} has no rounds for timeframe '{timeframe}'.",
            "Use a timeframe that belongs to the task.",
            field="timeframe",
        )
    pending = next((row for row in selected if row.state != "done"), None)
    if pending is not None:
        raise SlabError(
            "round_not_finished",
            f"Round {pending.round_number} ({pending.round_key}) of task "
            f"{task_id} is not finished.",
            "Wait for the round to finish and build the families again.",
            details={
                "round": pending.round_number,
                "round_key": pending.round_key,
            },
        )
    return selected

def read_marked_lines(folder, rounds, stop_check=None):
    lines = []
    for row in rounds:
        _check(stop_check)
        lines.extend(
            read_round_lines(
                folder,
                row.round_number,
                row.round_key,
                marked_only=True,
            )
        )
    return lines
