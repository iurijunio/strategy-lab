import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from job_support import make_project, make_task
from worker_support import wait_for

from strategy_lab.jobs.worker.candles import CandlePool
from strategy_lab.jobs.worker.context import WorkerContext
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.jobs.worker.runner import run_task
from strategy_lab.jobs.worker.runtime import TaskRuntime
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import (
    change_state,
    get_task,
    request_task_action,
)


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


class LockHolder(threading.Thread):
    def __init__(self, path):
        super().__init__(daemon=True)
        self.path = path
        self.ready = threading.Event()
        self.release = threading.Event()

    def run(self):
        with file_lock(self.path):
            self.ready.set()
            self.release.wait(30)


def hold_lock(data_path):
    holder = LockHolder(data_path / "import.lock")
    holder.start()
    assert holder.ready.wait(5)
    return holder


def run_in_thread(root):
    results = []
    errors = []

    def target():
        try:
            results.append(run_worker(root, stream=Quiet(), signature="sig"))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread, results, errors


@pytest.mark.parametrize(
    ("action", "expected"),
    [("pause", "paused"), ("cancel", "cancelled")],
)
def test_pause_and_cancel_are_honoured_while_waiting_for_import_lock(
    tmp_path, action, expected
):
    project = make_project(tmp_path)
    task = make_task(project)
    holder = hold_lock(project.data_path)
    thread, results, errors = run_in_thread(project.root)
    try:
        wait_for(lambda: get_task(project.data_path, task.id).state == "running")
        time.sleep(0.15)
        assert get_task(project.data_path, task.id).state == "running"
        started = time.monotonic()
        assert request_task_action(project.data_path, task.id, action)
        wait_for(
            lambda: get_task(project.data_path, task.id).state == expected,
            timeout=2,
        )
        assert time.monotonic() - started < 1.5
        thread.join(10)
    finally:
        holder.release.set()
        holder.join(5)
        if thread.is_alive():
            thread.join(5)
    assert not thread.is_alive() and not errors, errors
    final = get_task(project.data_path, task.id)
    assert final.state == expected
    assert final.configuration is None
    assert results[0]["tasks"][0]["state"] == expected


def test_shutdown_is_honoured_while_waiting_for_import_lock(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    assert change_state(project.data_path, task.id, "queued", "running")
    holder = hold_lock(project.data_path)
    shutdown = threading.Event()
    pool = ThreadPoolExecutor(max_workers=1)
    context = WorkerContext(
        root=project.root,
        data_path=project.data_path,
        signature="sig",
        pool=pool,
        candles=CandlePool(),
        signal_cache_mb=8,
        max_memory_mb=1024,
        shutdown=shutdown,
        on_change=lambda: None,
        prepare_lock=threading.Lock(),
    )
    runtime = TaskRuntime(task.id, task.strategy, task.instrument)
    thread = threading.Thread(
        target=run_task, args=(context, runtime, task.id), daemon=True
    )
    try:
        thread.start()
        time.sleep(0.2)
        assert thread.is_alive()
        started = time.monotonic()
        shutdown.set()
        thread.join(2)
        assert time.monotonic() - started < 1.5
    finally:
        holder.release.set()
        holder.join(5)
        if thread.is_alive():
            thread.join(5)
        pool.shutdown(wait=True, cancel_futures=True)
    assert not thread.is_alive()
    final = get_task(project.data_path, task.id)
    assert final.state == "failed"
    assert final.failure_code == "worker_interrupted"


def test_task_waiting_for_prepare_turn_is_cancelled_while_other_task_waits(
    tmp_path,
):
    project = make_project(
        tmp_path,
        device={"cores": 2, "max_parallel_jobs": 2, "signal_cache_mb": 8},
    )
    first = make_task(project)
    holder = hold_lock(project.data_path)
    thread, results, errors = run_in_thread(project.root)
    try:
        wait_for(lambda: get_task(project.data_path, first.id).state == "running")
        time.sleep(0.15)
        second = make_task(project)
        wait_for(lambda: get_task(project.data_path, second.id).state == "running")
        time.sleep(0.15)
        started = time.monotonic()
        assert request_task_action(project.data_path, second.id, "cancel")
        wait_for(
            lambda: get_task(project.data_path, second.id).state == "cancelled",
            timeout=2,
        )
        assert time.monotonic() - started < 1.5
        assert get_task(project.data_path, first.id).state == "running"
        holder.release.set()
        holder.join(5)
        thread.join(30)
    finally:
        holder.release.set()
        if thread.is_alive():
            thread.join(5)
    assert not thread.is_alive() and not errors, errors
    assert get_task(project.data_path, first.id).state == "done"
    assert get_task(project.data_path, second.id).state == "cancelled"


def test_running_task_continues_while_another_task_waits_for_import_lock(
    tmp_path, monkeypatch
):
    from worker_support import slow_evaluate

    project = make_project(
        tmp_path,
        sheet={
            "last_entry_time": "12:00",
            "forced_close_time": "12:00",
            "stop_points": {"default": {"from": 100, "to": 1400, "step": 100}},
        },
        device={"cores": 2, "max_parallel_jobs": 2, "signal_cache_mb": 8},
    )
    running = make_task(project)
    slow_evaluate(monkeypatch, delay=0.08)
    thread, results, errors = run_in_thread(project.root)
    wait_for(
        lambda: any(
            row.state == "running" for row in list_rounds(project.data_path, running.id)
        ),
        timeout=40,
    )
    waiting = make_task(project)
    with file_lock(project.data_path / "import.lock"):
        wait_for(lambda: get_task(project.data_path, waiting.id).state == "running")
        wait_for(
            lambda: get_task(project.data_path, running.id).state == "done",
            timeout=40,
        )
        assert get_task(project.data_path, waiting.id).state == "running"
    thread.join(60)
    assert not thread.is_alive() and not errors, errors
    assert get_task(project.data_path, waiting.id).state == "done"
    assert results[0]["tasks"][0]["state"] == "done"
