from pathlib import Path
import re

from strategy_lab.errors import SlabError
from strategy_lab.jobs.prepare.configuration import job_plan
from strategy_lab.mining.families import grouping
from strategy_lab.mining.families.family_file import (
    FAMILY_FORMAT_VERSION,
    write_family_file,
)
from strategy_lab.mining.families.lines import (
    read_marked_lines,
    task_folder,
    timeframe_rounds,
)
from strategy_lab.mining.families.trades import recompute_lines
from strategy_lab.storage.candles.pins import read_task_candles
from strategy_lab.storage.queue.errors import task_not_found
from strategy_lab.storage.queue.tasks import get_task

_TIMEFRAME = re.compile(r"M([1-9][0-9]{0,3})")


def _check(stop_check):
    if stop_check is not None:
        stop_check()


def _timeframe(value):
    match = _TIMEFRAME.fullmatch(value) if isinstance(value, str) else None
    if match is None or not 1 <= int(match.group(1)) <= 1440:
        raise SlabError(
            "usage_error",
            f"Unknown timeframe '{value}'.",
            "Use a timeframe as M followed by minutes from 1 to 1440.",
            field="timeframe",
        )
    return value


def build_families(
    data_path: Path,
    task_id: int,
    timeframe: str,
    *,
    min_equal_trades: float,
    cores: int = 1,
    stop_check=None,
):
    grouping.limit_fraction(min_equal_trades)
    if isinstance(cores, bool) or not isinstance(cores, int) or cores < 1:
        raise ValueError("cores must be a positive integer")
    _timeframe(timeframe)
    data_path = Path(data_path)
    task = get_task(data_path, int(task_id))
    if task is None:
        raise task_not_found(task_id)
    if task.configuration is None:
        raise SlabError(
            "task_state_invalid",
            f"Task {task.id} has no prepared configuration.",
            "Start a new task or run the existing one with 'slab worker'.",
            details={"state": task.state},
        )
    folder = task_folder(data_path, task)
    rounds = timeframe_rounds(data_path, task.id, timeframe)
    lines = read_marked_lines(folder, rounds, stop_check)
    job = job_plan(task.configuration, task.strategy, task.instrument)
    keys = {}
    if lines:
        pinned = read_task_candles(data_path, task.id)
        keys = recompute_lines(
            lines,
            job.strategy,
            job.sheet,
            pinned.candles,
            timeframe,
            cores,
            stop_check,
        )
    _check(stop_check)
    families = grouping.form_families(
        timeframe, lines, keys, min_equal_trades, stop_check
    )
    _check(stop_check)
    document = {
        "schema_version": FAMILY_FORMAT_VERSION,
        "timeframe": timeframe,
        "min_equal_trades": float(min_equal_trades),
        "line_count": len(lines),
        "families": families,
    }
    path = write_family_file(folder, timeframe, document)
    return {
        "timeframe": timeframe,
        "lines": len(lines),
        "families": len(families),
        "file": str(path),
    }
