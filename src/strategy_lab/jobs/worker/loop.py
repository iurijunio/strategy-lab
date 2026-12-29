from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import sys
import threading
import time
from typing import Any, TextIO

from strategy_lab.config.device_create import ensure_device_config
from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.jobs.prepare.signature import code_signature
from strategy_lab.jobs.screen.render import render_screen
from strategy_lab.jobs.screen.terminal import TerminalScreen
from strategy_lab.jobs.state.control import interrupt_error
from strategy_lab.jobs.state.folders import (
    remove_pending_task_folders,
    resolve_task_folder,
)
from strategy_lab.jobs.state.worker_lock import (
    remove_interrupted_round_leftovers,
    worker_session,
)
from strategy_lab.jobs.state.worker_process import (
    WORKER_RENEW_ENV,
    start_worker,
)
from strategy_lab.jobs.worker.answer import (
    build_answer,
    merge_runtimes,
    recovered_entries,
)
from strategy_lab.jobs.worker.candles import CandlePool
from strategy_lab.jobs.worker.context import WorkerContext
from strategy_lab.jobs.worker.files import directory_size
from strategy_lab.jobs.worker.joins import JoinRunner
from strategy_lab.jobs.worker.memory import (
    memory_error,
    over_memory_limit,
    release_memory,
)
from strategy_lab.jobs.worker.runner import Renewal, run_task
from strategy_lab.jobs.worker.runtime import TaskRuntime
from strategy_lab.platform import hardware
from strategy_lab.platform.data_path import prepare_data_path, resolve_data_path
from strategy_lab.platform.temp_cleanup import remove_stale_duckdb_folders
from strategy_lab.storage.database import DATABASE_FILENAME
from strategy_lab.storage.queue.family_joins import (
    fail_queued_joins,
    next_queued_join,
)
from strategy_lab.storage.queue.run_requested import unmark_queued_run_requested
from strategy_lab.storage.queue.tasks import (
    change_state,
    next_queued_task,
)

POLL_SECONDS = 0.05


def _unmark_on_interrupt(data_path: Path | None) -> None:
    if data_path is None:
        return
    try:
        if (Path(data_path) / DATABASE_FILENAME).is_file():
            unmark_queued_run_requested(data_path)
            fail_queued_joins(
                data_path,
                "worker_interrupted",
                "The worker was interrupted while family joins were queued.",
            )
    except SlabError:
        pass


def run_worker(
    root: Path,
    *,
    stream: TextIO | None = None,
    width: int | None = None,
    signature: str | None = None,
) -> dict[str, Any]:
    data_path: Path | None = None
    try:
        root = Path(root)
        ensure_device_config(root)
        device = load_config(root, "device").model
        data_path = prepare_data_path(
            resolve_data_path(root.absolute(), device.data_path)
        )
        current_signature = code_signature() if signature is None else signature
        renewal = Renewal() if os.environ.get(WORKER_RENEW_ENV) == "1" else None
        runtimes: dict[int, TaskRuntime] = {}
        recovered: list[dict[str, Any]] = []
        first_pass = True
        renew = False
        while True:
            try:
                with worker_session(data_path) as recovered_ids:
                    recovered.extend(recovered_entries(data_path, recovered_ids))
                    if first_pass:
                        remove_stale_duckdb_folders()
                        remove_interrupted_round_leftovers(data_path)
                        remove_pending_task_folders(data_path)
                    pass_runtimes = _run_loop(
                        root,
                        data_path,
                        device,
                        current_signature,
                        stream,
                        width,
                        renewal,
                    )
                    merge_runtimes(runtimes, pass_runtimes)
            except SlabError as exc:
                if exc.code != "worker_running" or first_pass:
                    raise
                break
            first_pass = False
            if renewal is not None and renewal.active():
                renew = True
                break
            if (
                next_queued_task(data_path) is None
                and next_queued_join(data_path) is None
            ):
                break
        answer = build_answer(data_path, runtimes)
        if renew and (
            next_queued_task(data_path) is not None
            or next_queued_join(data_path) is not None
        ):
            start_worker(root)
        answer["recovered"] = recovered
        return answer
    except KeyboardInterrupt:
        _unmark_on_interrupt(data_path)
        raise interrupt_error() from None
    except SlabError as exc:
        if exc.code == "worker_interrupted":
            _unmark_on_interrupt(data_path)
        raise


def _renewing(renewal: Renewal | None) -> bool:
    return renewal is not None and renewal.active()


def _run_loop(
    root: Path,
    data_path: Path,
    device,
    signature: str,
    stream: TextIO | None,
    width: int | None,
    renewal: Renewal | None = None,
) -> dict[int, TaskRuntime]:
    terminal = TerminalScreen(sys.stderr if stream is None else stream)
    columns = int(width) if width is not None else terminal.width
    cores = max(1, int(device.cores))
    max_jobs = max(1, int(device.max_parallel_jobs))
    max_memory = int(device.max_memory_mb)
    pool = ThreadPoolExecutor(max_workers=cores)
    candles = CandlePool()
    shutdown = threading.Event()
    lock = threading.RLock()
    runtimes: dict[int, TaskRuntime] = {}
    threads: dict[int, threading.Thread] = {}
    order = [0]
    dirty = threading.Event()

    def on_change() -> None:
        dirty.set()

    context = WorkerContext(
        root=root,
        data_path=data_path,
        signature=signature,
        pool=pool,
        candles=candles,
        signal_cache_mb=int(device.signal_cache_mb),
        max_memory_mb=max_memory,
        shutdown=shutdown,
        on_change=on_change,
        prepare_lock=threading.Lock(),
        renewal=renewal,
    )
    def release_after_join() -> None:
        with lock:
            busy = any(thread.is_alive() for thread in threads.values())
        if not busy:
            release_memory()

    joins = JoinRunner(context, cores, max_memory, release_after_join)

    def redraw() -> None:
        with lock:
            snapshots = []
            for runtime in sorted(runtimes.values(), key=lambda item: item.task_id):
                folder = resolve_task_folder(
                    data_path, runtime.task_id, runtime.result_folder
                )
                snapshots.append(
                    runtime.snapshot(
                        now=time.monotonic(),
                        folder_bytes=directory_size(folder)
                        if folder is not None
                        else 0,
                        memory_bytes=hardware.process_memory_bytes(),
                        memory_limit_mb=max_memory,
                    )
                )
        terminal.draw(render_screen(snapshots, columns))

    memory_failed = False
    try:
        while True:
            _reap_finished(threads, lock)
            joins.reap()
            with lock:
                no_threads = not threads
            if no_threads and not joins.active() and memory_failed:
                memory_bytes = hardware.process_memory_bytes()
                if over_memory_limit(max_memory, memory_bytes):
                    redraw()
                    raise memory_error(max_memory, memory_bytes)
            if not joins.active() and not _renewing(renewal):
                next_join = next_queued_join(data_path)
                if next_join is not None:
                    memory_bytes = hardware.process_memory_bytes()
                    if over_memory_limit(max_memory, memory_bytes):
                        if joins.fail_over_limit(next_join, int(memory_bytes)):
                            memory_failed = True
                            dirty.set()
                    else:
                        joins.start(next_join)
            while not _renewing(renewal):
                with lock:
                    if len(threads) >= max_jobs:
                        break
                queued = next_queued_task(data_path)
                if queued is None:
                    break
                if not change_state(data_path, queued.id, "queued", "running"):
                    continue
                runtime = TaskRuntime(queued.id, queued.strategy, queued.instrument)
                runtime.update(
                    state="running",
                    result_folder=queued.result_folder or "",
                    total_rounds=queued.total_rounds,
                )
                with lock:
                    runtimes[queued.id] = runtime
                    order[0] += 1
                    runtime.started_order = order[0]
                    thread = threading.Thread(
                        target=_task_entry,
                        args=(context, runtime, queued.id),
                        name=f"task-{queued.id}",
                        daemon=False,
                    )
                    threads[queued.id] = thread
                thread.start()
                dirty.set()
            memory_bytes = hardware.process_memory_bytes()
            over = over_memory_limit(max_memory, memory_bytes)
            with lock:
                active = [
                    runtimes[task_id] for task_id in threads if task_id in runtimes
                ]
            if joins.active() and over:
                if joins.request_memory_failure(int(memory_bytes)):
                    memory_failed = True
                    dirty.set()
            elif active and over:
                latest = max(active, key=lambda item: item.started_order)
                if not latest.memory_failure.is_set():
                    latest.update(memory_failure_bytes=int(memory_bytes))
                    latest.memory_failure.set()
                    memory_failed = True
                    dirty.set()
            elif not active and not joins.active() and memory_failed and over:
                redraw()
                raise memory_error(max_memory, memory_bytes)
            if dirty.is_set():
                dirty.clear()
                redraw()
            with lock:
                still_running = bool(threads)
            if (
                not still_running
                and not joins.active()
                and (
                    _renewing(renewal)
                    or (
                        next_queued_task(data_path) is None
                        and next_queued_join(data_path) is None
                    )
                )
            ):
                break
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        shutdown.set()
        _join_all(threads, lock)
        joins.wait()
        dirty.clear()
        redraw()
        raise interrupt_error() from None
    except BaseException:
        shutdown.set()
        _join_all(threads, lock)
        joins.wait()
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        if dirty.is_set() or not shutdown.is_set():
            redraw()
    return runtimes


def _task_entry(context: WorkerContext, runtime: TaskRuntime, task_id: int) -> None:
    try:
        run_task(context, runtime, task_id)
    finally:
        context.on_change()


def _reap_finished(threads, lock) -> None:
    with lock:
        finished = [
            task_id for task_id, thread in threads.items() if not thread.is_alive()
        ]
    for task_id in finished:
        thread = threads.get(task_id)
        if thread is not None:
            thread.join()
        with lock:
            threads.pop(task_id, None)


def _join_all(threads, lock) -> None:
    while True:
        with lock:
            alive = [thread for thread in threads.values() if thread.is_alive()]
        if not alive:
            break
        for thread in alive:
            thread.join(timeout=POLL_SECONDS)
    with lock:
        for thread in threads.values():
            thread.join()
