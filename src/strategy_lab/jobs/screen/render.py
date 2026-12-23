from collections.abc import Sequence

from strategy_lab.jobs.screen.model import TaskScreen
from strategy_lab.platform.hardware import BYTES_PER_MEGABYTE

LAST_ROUNDS_SHOWN = 3


def _fit(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 3] + "..."


def _bytes(value: int) -> str:
    if value < 1024:
        return f"{int(value)} B"
    if value < BYTES_PER_MEGABYTE:
        return f"{value / 1024:.1f} KB"
    return f"{value / BYTES_PER_MEGABYTE:.1f} MB"


def _duration(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _round_text(value: int | None) -> str:
    return "-" if value is None else str(int(value))


def _estimate_text(value: float | None) -> str:
    if value is None:
        return "not available yet"
    return _duration(value)


def _wide(task: TaskScreen) -> list[str]:
    lines = [
        f"Task {task.task_id}: {task.strategy} | {task.instrument} | {task.state}",
        f"folder: {task.result_folder} ({_bytes(task.folder_bytes)})"
        f" | memory: {task.memory_bytes / BYTES_PER_MEGABYTE:.1f}"
        f"/{task.memory_limit_mb} MB",
        f"round: {_round_text(task.current_round)}/{_round_text(task.total_rounds)}"
        f" | tests: {task.current_tests}/{task.tests_ceiling}"
        f" | finds: {task.find_count} (min FR {float(task.min_fr)})",
        f"elapsed: {_duration(task.elapsed_seconds)}"
        f" | estimate: {_estimate_text(task.estimate_seconds)}",
    ]
    for line in task.finished_rounds[-LAST_ROUNDS_SHOWN:]:
        lines.append(
            f"round {line.round_number}: {line.tests} tests,"
            f" {line.find_count} finds, {_duration(line.elapsed_seconds)},"
            f" {line.end_reason}"
        )
    for warning in task.warnings:
        lines.append(f"warning: {warning}")
    return lines


def _narrow(task: TaskScreen) -> list[str]:
    lines = [
        f"Task {task.task_id} {task.strategy}/{task.instrument}",
        f"state: {task.state}",
        f"folder: {task.result_folder}",
        f"size: {_bytes(task.folder_bytes)}",
        f"memory: {task.memory_bytes / BYTES_PER_MEGABYTE:.1f}"
        f"/{task.memory_limit_mb} MB",
        f"round: {_round_text(task.current_round)}/{_round_text(task.total_rounds)}",
        f"tests: {task.current_tests}/{task.tests_ceiling}",
        f"finds: {task.find_count} FR {float(task.min_fr)}",
        f"elapsed: {_duration(task.elapsed_seconds)}",
        f"estimate: {_estimate_text(task.estimate_seconds)}",
    ]
    for line in task.finished_rounds[-LAST_ROUNDS_SHOWN:]:
        lines.append(
            f"r{line.round_number}: {line.tests} tests, {line.find_count} finds,"
            f" {_duration(line.elapsed_seconds)}, {line.end_reason}"
        )
    for warning in task.warnings:
        lines.append(f"warn: {warning}")
    return lines


def render_screen(tasks: Sequence[TaskScreen], width: int) -> str:
    columns = max(1, int(width))
    blocks = []
    for task in tasks:
        lines = _wide(task) if columns >= 72 else _narrow(task)
        blocks.append("\n".join(_fit(line, columns) for line in lines))
    if not blocks:
        return ""
    return "\n\n".join(blocks) + "\n"
