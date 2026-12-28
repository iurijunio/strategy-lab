from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.common import require_data_path, require_task
from strategy_lab.jobs.manage.family_store import attach_family_ids
from strategy_lab.jobs.manage.line_trades import trade_payload
from strategy_lab.jobs.prepare.configuration import WEEKDAYS, job_plan
from strategy_lab.jobs.prepare.signature import code_signature
from strategy_lab.mining.files.line_ids import parse_line_id
from strategy_lab.mining.files.line_reader import read_line
from strategy_lab.mining.files.result_folder import resolve_task_folder
from strategy_lab.mining.files.round_files import parse_round_key, round_paths
from strategy_lab.mining.planning.time_value import minutes_value
from strategy_lab.platform.links import is_link
from strategy_lab.storage.candles.pins import read_task_candles
from strategy_lab.storage.queue.rounds import list_rounds
from trading_core.contracts.errors import ContractError
from trading_core.engine import fast
from trading_core.engine.function_check import check_signal
from trading_core.engine.rules import Rules
from trading_core.engine.run import compute_signals, execute

ROUND_CODES = frozenset(
    {
        "round_file_not_found",
        "round_file_corrupted",
        "round_format_unsupported",
        "query_memory_limit",
    }
)


def _line_not_found(line_id, task_id):
    return SlabError(
        "line_not_found",
        f"Line '{line_id}' was not found in task {task_id}.",
        "Use a line id from 'slab search results'.",
    )


def _finished_round(data_path, task, round_number):
    rows = list_rounds(data_path, task.id)
    selected = next(
        (
            row
            for row in rows
            if row.round_number == round_number and row.state == "done"
        ),
        None,
    )
    if selected is not None:
        return selected
    current = next((row for row in rows if row.round_number == round_number), None)
    details = {"round": int(round_number)}
    if current is not None:
        details["state"] = current.state
    raise SlabError(
        "round_not_finished",
        f"Round {int(round_number)} of task {task.id} is not finished.",
        "Wait for the round to finish or choose another line.",
        details=details,
    )


def _round_error(exc, round_number, round_key):
    details = {"round": int(round_number), "round_key": round_key}
    raise SlabError(
        exc.code,
        f"Round {int(round_number)} ({round_key}): {exc.message}",
        exc.hint,
        file=exc.file,
        details=details,
    ) from None


def _folder_error(round_number, round_key, task_id, invalid=False):
    label = "an invalid round key or folder" if invalid else "no result folder"
    return SlabError(
        "round_file_not_found",
        f"Round {int(round_number)} ({round_key}) of task {task_id} has {label}.",
        "Run the round again or start a new task.",
        details={"round": int(round_number), "round_key": round_key},
    )


def _read_line(data_path, task, round_row, line_index, line_id):
    folder = resolve_task_folder(data_path, task.id, task.result_folder)
    if folder is None or is_link(folder):
        raise _folder_error(round_row.round_number, round_row.round_key, task.id)
    try:
        round_paths(folder, round_row.round_key)
    except ValueError:
        raise _folder_error(
            round_row.round_number, round_row.round_key, task.id, invalid=True
        ) from None
    try:
        line = read_line(
            folder,
            round_row.round_number,
            round_row.round_key,
            line_index,
        )
    except SlabError as exc:
        if exc.code in ROUND_CODES:
            _round_error(exc, round_row.round_number, round_row.round_key)
        raise
    if line is None:
        raise _line_not_found(line_id, task.id)
    return line


def _window_minutes(line):
    window = line["window"]
    return (
        minutes_value(window["start"]),
        minutes_value(window["end"]),
        minutes_value(window["close"]),
    )


def _weekdays(line):
    days = []
    for name in line["weekdays"]:
        if name not in WEEKDAYS:
            raise SlabError(
                "round_file_corrupted",
                f"Line {line.get('round')} has an invalid weekday '{name}'.",
                "Delete the round files and run the round again.",
            )
        days.append(WEEKDAYS[name])
    return tuple(sorted(days))


def _make_rules(line, sheet, capacity):
    (
        timeframe,
        direction,
        stop_type,
        target_type,
        exit_mode,
    ) = parse_round_key(line["round_key"])
    if target_type != "stop_multiple":
        raise SlabError(
            "round_format_unsupported",
            f"Round {line.get('round')} uses target type '{target_type}'.",
            "Use the program version that wrote the round.",
        )
    if stop_type == "points":
        stop_points = line["stop"]
        stop_percent = None
    elif stop_type == "percent":
        stop_points = None
        stop_percent = float(line["stop"])
    else:
        raise SlabError(
            "round_format_unsupported",
            f"Round {line.get('round')} uses stop type '{stop_type}'.",
            "Use the program version that wrote the round.",
        )
    start, end, close = _window_minutes(line)
    return Rules(
        direction=direction,
        weekdays=_weekdays(line),
        entry_start=start,
        entry_end=end,
        forced_close=close,
        contracts=1,
        exit_mode=exit_mode,
        stop_points=stop_points,
        stop_percent=stop_percent,
        target_multiple=float(line["target"]),
        slippage_ticks=sheet.slippage_ticks,
        capacity=capacity,
    )


def _values(strategy, line):
    parameters = line["parameters"]
    values = {}
    for param in strategy.params:
        if param.name not in parameters:
            raise SlabError(
                "strategy_invalid",
                f"Strategy '{strategy.name}' needs parameter '{param.name}', "
                "which is missing from the line.",
                "Use the program version that wrote the round.",
            )
        values[param.name] = parameters[param.name]
    return values


def _bars(candles):
    return {
        "ts": candles.ts,
        "open": candles.open,
        "high": candles.high,
        "low": candles.low,
        "close": candles.close,
        "volume": candles.volume,
    }


def compute_line(root: Path, task_id: int, line_id: str) -> dict[str, Any]:
    parsed = parse_line_id(line_id)
    if parsed is None:
        raise _line_not_found(line_id, task_id)
    round_number, line_index = parsed
    data_path = require_data_path(root, task_id)
    task = require_task(data_path, task_id)
    round_row = _finished_round(data_path, task, round_number)
    line = _read_line(data_path, task, round_row, line_index, line_id)
    if task.configuration is None:
        raise SlabError(
            "task_state_invalid",
            f"Task {task_id} has no prepared configuration.",
            "Start a new task or run the existing one with 'slab worker'.",
            details={"state": task.state},
        )
    job = job_plan(task.configuration, task.strategy, task.instrument)
    strategy = job.strategy
    try:
        check_signal(strategy)
    except ContractError as exc:
        raise SlabError(
            "strategy_invalid",
            f"Strategy '{task.strategy}' cannot run: {exc}.",
            "Fix the strategy signal to compile with nopython and nogil, "
            "without parallel, fastmath, disk cache or Python callbacks.",
        ) from None
    sheet = job.sheet
    timeframe = parse_round_key(line["round_key"])[0]
    values = _values(strategy, line)
    base_rules = _make_rules(line, sheet, 1)
    candles = read_task_candles(data_path, task.id).candles
    bars = _bars(candles)
    signals = compute_signals(strategy, values, bars, int(timeframe[1:]), sheet)
    market = fast.prepare_market(bars, base_rules)
    candidates = fast.find_candidates(signals, market, base_rules)
    capacity = max(1, int(candidates.entry_bars.size))
    rules = _make_rules(line, sheet, capacity)
    del market, candidates
    trades = execute(signals, bars, rules, sheet)
    if trades.overflow:
        raise SlabError(
            "internal_error",
            "The line calculation exceeded its trade capacity.",
            "Report this problem with the command you ran.",
        )
    rows, equity, check = trade_payload(
        trades,
        line,
        code_changed=task.code_signature != code_signature(),
        sheet=sheet,
        rules=rules,
    )
    attach_family_ids(data_path, task, [line])
    return {
        "line": line,
        "check": check,
        "trades": rows,
        "equity": equity,
    }
