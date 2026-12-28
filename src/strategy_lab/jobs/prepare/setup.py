from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from strategy_lab import strategies as strategy_registry
from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.importing.importer import SETTINGS_HINT
from strategy_lab.jobs.prepare.configuration import (
    JobPlan,
    configuration_models,
    configuration_snapshot,
    job_plan,
)
from strategy_lab.jobs.prepare.import_guard import ImportWarning, import_if_due
from strategy_lab.mining.files.result_folder import (
    ensure_task_folder,
    resolve_task_folder,
    result_folder_path,
)
from strategy_lab.mining.planning.windows import WindowWarning
from strategy_lab.platform.file_lock import LockWait
from strategy_lab.storage.candles.pins import pin_task_candles
from strategy_lab.storage.queue.candle_files import list_task_candle_files
from strategy_lab.storage.queue.errors import task_not_found
from strategy_lab.storage.queue.models import Task
from strategy_lab.storage.queue.tasks import get_task, update_task
from trading_core.contracts.errors import ContractError
from trading_core.engine.function_check import check_signal
from trading_core.instruments.clock import local_day


@dataclass(frozen=True, slots=True)
class TaskSetup:
    task: Task
    job: JobPlan
    warnings: tuple[ImportWarning | WindowWarning, ...]


def _time_warnings(job: JobPlan, on_warning) -> tuple[WindowWarning, ...]:
    warnings = job.plan.warnings
    if on_warning is not None:
        for warning in warnings:
            on_warning(warning)
    return warnings


def prepare_task(
    root: Path,
    data_path: Path,
    task_id: int,
    current_signature: str,
    *,
    checkpoint=None,
    wait_checkpoint=None,
    now: datetime | None = None,
    on_warning=None,
    lock_wait: LockWait | None = None,
) -> TaskSetup:
    task = get_task(data_path, task_id)
    if task is None:
        raise task_not_found(task_id)
    if task.code_signature is not None and task.code_signature != current_signature:
        raise SlabError(
            "code_changed",
            f"Task {task_id} started with a different code version.",
            "Start a new task; only tasks started with the current code can be resumed.",
        )
    if task.configuration is not None:
        if resolve_task_folder(data_path, task.id, task.result_folder) is None:
            raise SlabError(
                "internal_error",
                f"Task {task_id} has an invalid result folder.",
                "Start a new task with a fresh configuration.",
            )
        job = job_plan(task.configuration, task.strategy, task.instrument)
        return TaskSetup(
            task=task,
            job=job,
            warnings=_time_warnings(job, on_warning),
        )
    check = checkpoint if checkpoint is not None else _no_checkpoint
    wait = (
        LockWait(checkpoint=wait_checkpoint)
        if lock_wait is None and wait_checkpoint is not None
        else lock_wait
    )
    if wait is None:
        wait = LockWait(checkpoint=check)
    check()
    clicked = (
        None
        if task.click_configuration is None
        else configuration_models(task.click_configuration)
    )
    if clicked is None:
        instrument_loaded = load_config(root, f"instruments/{task.instrument}")
        sheet = instrument_loaded.model
    else:
        sheet = clicked.sheet
    warning = import_if_due(
        data_path,
        root,
        task.instrument,
        sheet,
        now=now,
        lock_wait=wait,
    )
    warnings = () if warning is None else (warning,)
    if warning is not None and on_warning is not None:
        on_warning(warning)
    check()
    strategy = strategy_registry.get_strategy(task.strategy)
    try:
        check_signal(strategy)
    except ContractError as exc:
        raise SlabError(
            "strategy_invalid",
            f"Strategy '{task.strategy}' cannot run: {exc}.",
            "Fix the strategy signal to compile with nopython and nogil, "
            "without parallel, fastmath, disk cache or Python callbacks.",
        ) from None
    pin_task_candles(data_path, task.id, sheet.holdout_months, lock_wait=wait)
    _check_pinned_settings(list_task_candle_files(data_path, task.id), sheet)
    if clicked is None:
        strategy_loaded = load_config(root, f"strategies/{task.strategy}")
        search_loaded = load_config(root, "search")
        strategy_model = strategy_loaded.model
        search_model = search_loaded.model
    else:
        strategy_model = clicked.strategy_config
        search_model = clicked.search
    snapshot = configuration_snapshot(
        strategy_model,
        search_model,
        sheet,
    )
    job = job_plan(snapshot, task.strategy, task.instrument)
    moment = datetime.now(timezone.utc) if now is None else now
    day = local_day(moment, sheet).isoformat()
    result_folder = result_folder_path(task.instrument, task.strategy, task.id, day)
    updated = update_task(
        data_path,
        task.id,
        configuration=snapshot,
        code_signature=current_signature,
        total_rounds=len(job.plan.rounds),
        result_folder=result_folder,
        family_timeframes=tuple(
            dict.fromkeys(item.timeframe for item in job.plan.rounds)
        ),
    )
    if updated is None:
        raise task_not_found(task.id)
    ensure_task_folder(data_path, task.id, result_folder)
    saved = get_task(data_path, task.id)
    if saved is None:
        raise task_not_found(task.id)
    saved_job = job_plan(saved.configuration, saved.strategy, saved.instrument)
    time_warnings = _time_warnings(saved_job, on_warning)
    return TaskSetup(
        task=saved,
        job=saved_job,
        warnings=warnings + time_warnings,
    )


def _no_checkpoint():
    return None


def _check_pinned_settings(pins, sheet) -> None:
    differences = []
    seen = set()
    pairs = (
        ("price_scale", "price_scale"),
        ("timezone", "timezone"),
        ("clock_offset_minutes", "clock_offset_minutes"),
    )
    for pin in pins:
        for name, attribute in pairs:
            if name in seen:
                continue
            stored = getattr(pin, attribute)
            current = getattr(sheet, attribute)
            if stored != current:
                seen.add(name)
                differences.append(f"{name} (stored {stored}, sheet {current})")
    if differences:
        raise SlabError(
            "source_invalid",
            "Stored candles use different instrument settings: "
            + ", ".join(differences)
            + ".",
            SETTINGS_HINT,
        )
