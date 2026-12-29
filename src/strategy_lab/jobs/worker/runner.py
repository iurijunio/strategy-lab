from datetime import datetime, timezone
from pathlib import Path
import threading
import time

from strategy_lab.errors import SlabError
from strategy_lab.jobs.prepare.configuration import JobPlan, weekdays_from_sheet
from strategy_lab.jobs.prepare.setup import prepare_task
from strategy_lab.jobs.screen.model import RoundLine
from strategy_lab.jobs.state.control import (
    TaskCancelled,
    complete_task,
    finish_failure,
    interrupt_error,
    mark_cancelled,
    pause_task,
)
from strategy_lab.jobs.worker.context import WorkerContext
from strategy_lab.jobs.worker.memory import memory_error, release_memory
from strategy_lab.jobs.worker.runtime import TaskRuntime
from strategy_lab.mining.evaluation.prepared import prepare_round
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from strategy_lab.mining.files.result_folder import resolve_task_folder
from strategy_lab.mining.files.round_store import run_and_store_round
from strategy_lab.mining.planning.time_value import minutes_value
from strategy_lab.storage.queue.models import Task
from strategy_lab.storage.queue.rounds import (
    list_rounds,
    record_round_result,
    start_round,
    update_round_progress,
)
from strategy_lab.storage.queue.tasks import get_task, requeue_running
from trading_core.instruments.clock import local_day

PROGRESS_INTERVAL_SECONDS = 0.5
ROUNDS_BEFORE_RENEWAL = 5


class TaskPaused(Exception):
    pass


class Renewal:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._finished = 0
        self._active = False

    def active(self) -> bool:
        with self._lock:
            return self._active

    def round_finished(self) -> bool:
        with self._lock:
            self._finished += 1
            if self._finished >= ROUNDS_BEFORE_RENEWAL:
                self._active = True
            return self._active


class _Checks:
    def __init__(self, context: WorkerContext, runtime: TaskRuntime, task_id: int):
        self.context = context
        self.runtime = runtime
        self.task_id = task_id

    def _read(self) -> Task:
        task = get_task(self.context.data_path, self.task_id)
        if (
            task is None
            or task.state == "cancelled"
            or task.pending_request == "cancel"
        ):
            raise TaskCancelled()
        if self.runtime.memory_failure.is_set():
            raise memory_error(
                self.context.max_memory_mb, self.runtime.memory_failure_bytes
            )
        if self.context.shutdown.is_set():
            raise interrupt_error()
        return task

    def __call__(self) -> None:
        self._read()

    def during_wait(self) -> None:
        task = self._read()
        if task.pending_request == "pause":
            raise TaskPaused()


def run_task(context: WorkerContext, runtime: TaskRuntime, task_id: int) -> None:
    checks = _Checks(context, runtime, task_id)
    try:
        runtime.update(state="running")
        context.on_change()
        setup = _prepare(context, runtime, task_id, checks)
        task = setup.task
        job = setup.job
        runtime.update(
            strategy=task.strategy,
            instrument=task.instrument,
            result_folder=task.result_folder or "",
            total_rounds=task.total_rounds,
            tests_ceiling=int(job.search.max_tests_per_round),
            min_fr=float(job.search.seed_min_fr),
            current_tests=0,
            find_count=0,
            current_round=None,
        )
        context.on_change()
        key, shared = context.candles.acquire(context.data_path, task)
        try:
            _run_rounds(context, runtime, task, job, shared, checks)
        finally:
            context.candles.release(key)
        _sync_state(context.data_path, runtime, task_id)
    except TaskPaused:
        pause_task(context.data_path, task_id)
        _sync_state(context.data_path, runtime, task_id)
    except TaskCancelled:
        mark_cancelled(context.data_path, task_id)
        _sync_state(context.data_path, runtime, task_id)
    except SlabError as exc:
        finish_failure(context.data_path, task_id, exc.code, exc.message)
        _sync_state(context.data_path, runtime, task_id)
    except BaseException as exc:
        message = str(exc) or type(exc).__name__
        finish_failure(context.data_path, task_id, "internal_error", message)
        _sync_state(context.data_path, runtime, task_id)
    finally:
        runtime.stop_round()
        context.on_change()


def _prepare(
    context: WorkerContext,
    runtime: TaskRuntime,
    task_id: int,
    checks: _Checks,
):
    while not context.prepare_lock.acquire(timeout=0.05):
        checks.during_wait()
    try:
        return prepare_task(
            context.root,
            context.data_path,
            task_id,
            context.signature,
            checkpoint=checks,
            wait_checkpoint=checks.during_wait,
            on_warning=lambda warning: runtime.add_warning(
                warning.code, warning.message
            ),
        )
    finally:
        context.prepare_lock.release()


def _sync_state(data_path: Path, runtime: TaskRuntime, task_id: int) -> None:
    task = get_task(data_path, task_id)
    runtime.update(state="deleted" if task is None else task.state)


def _run_rounds(
    context: WorkerContext,
    runtime: TaskRuntime,
    task: Task,
    job: JobPlan,
    shared,
    checks: _Checks,
) -> None:
    rounds = job.plan.rounds
    if task.total_rounds is not None and int(task.total_rounds) != len(rounds):
        raise SlabError(
            "internal_error",
            f"Task {task.id} expects {task.total_rounds} rounds, plan has {len(rounds)}.",
            "Start a new task with a fresh configuration.",
        )
    existing = {
        row.round_number: row for row in list_rounds(context.data_path, task.id)
    }
    for number in sorted(existing):
        row = existing[number]
        if row.state != "done" or row.summary is None:
            continue
        summary = row.summary
        line = RoundLine(
            number,
            int(summary.get("tests") or 0),
            int(summary.get("find_count") or 0),
            float(summary.get("elapsed_seconds") or 0.0),
            str(summary.get("end_reason") or ""),
        )
        runtime.add_finished_round(line)
        runtime.update(
            current_round=number,
            current_tests=line.tests,
            find_count=line.find_count,
        )
    weekdays = weekdays_from_sheet(job.sheet)
    last_entry = minutes_value(job.plan.last_entry_time)
    forced_close = minutes_value(job.plan.forced_close_time)
    main_parameters = tuple(job.strategy_config.main_parameters or ())
    cache = SignalCache.from_megabytes(context.signal_cache_mb)
    folder = resolve_task_folder(context.data_path, task.id, task.result_folder)
    if folder is None:
        raise SlabError(
            "internal_error",
            f"Task {task.id} has an invalid result folder.",
            "Start a new task with a fresh configuration.",
        )
    last_timeframe_round = {}
    for number, round_item in enumerate(rounds, start=1):
        last_timeframe_round[round_item.timeframe] = number
    for number, round_item in enumerate(rounds, start=1):
        row = existing.get(number)
        if row is not None and row.state == "done":
            continue
        checks()
        current = get_task(context.data_path, task.id)
        if current is not None and current.pending_request == "pause":
            pause_task(context.data_path, task.id)
            return
        runtime.update(
            state="running",
            current_round=number,
            current_tests=0,
            find_count=0,
        )
        runtime.round_started = time.monotonic()
        context.on_change()
        start_round(context.data_path, task.id, number, round_item.key)
        prepared = prepare_round(
            shared.candles,
            job.strategy,
            round_item,
            job.sheet,
            weekdays=weekdays,
            last_entry_time=last_entry,
            forced_close_time=forced_close,
            time_step_minutes=job.search.time_step_minutes,
            min_weekdays=job.search.min_weekdays,
            good_region_min_trades=job.search.good_region_min_trades,
            signal_cache=cache,
        )
        last_write = [None]

        def on_batch(progress, number=number, last_write=last_write):
            runtime.update(
                current_tests=int(progress.tests),
                find_count=int(progress.find_count),
                current_round=number,
            )
            _write_progress(context.data_path, task.id, number, progress, last_write)
            context.on_change()
            checks()
            return False

        def before_commit(result, number=number):
            checks()
            runtime.update(
                current_tests=int(result.tests),
                find_count=int(result.find_count),
                current_round=number,
            )
            context.on_change()
            return True

        try:
            summary = run_and_store_round(
                folder,
                prepared,
                job.search,
                pool=context.pool,
                main_parameters=main_parameters,
                on_batch=on_batch,
                before_commit=before_commit,
            )
        finally:
            prepared = None
        if summary is None:
            raise TaskCancelled()
        attempt_date = local_day(datetime.now(timezone.utc), job.sheet).isoformat()
        record_round_result(
            context.data_path,
            task.id,
            number,
            summary.to_dict(),
            attempt_date=attempt_date,
            join_timeframe=(
                round_item.timeframe
                if last_timeframe_round.get(round_item.timeframe) == number
                else None
            ),
        )
        line = RoundLine(
            number,
            int(summary.tests),
            int(summary.find_count),
            float(summary.elapsed_seconds),
            str(summary.end_reason),
        )
        runtime.add_finished_round(line)
        runtime.update(
            current_round=number,
            current_tests=line.tests,
            find_count=line.find_count,
        )
        context.on_change()
        release_memory()
        renewal = context.renewal
        if renewal is not None and renewal.round_finished():
            if any(
                later not in existing for later in range(number + 1, len(rounds) + 1)
            ):
                requeue_running(context.data_path, task.id)
                return
    complete_task(context.data_path, task.id)


def _write_progress(data_path, task_id, round_number, progress, last_write):
    now = time.monotonic()
    if last_write[0] is not None and now - last_write[0] < PROGRESS_INTERVAL_SECONDS:
        return
    last_write[0] = now
    update_round_progress(
        data_path,
        task_id,
        round_number,
        tests=int(progress.tests),
        find_count=int(progress.find_count),
    )
