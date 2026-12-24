import threading
import time
from dataclasses import replace

import pytest
from job_support import build_months, make_project, make_task
from source_support import write_source
from worker_support import wait_for

from strategy_lab.errors import SlabError
from strategy_lab.jobs.prepare.setup import prepare_task
from strategy_lab.jobs.worker import runner as runner_module
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.platform.file_lock import LockWait, file_lock
from strategy_lab.storage.candles.catalog import list_entries, replace_months
from strategy_lab.storage.queue.candle_files import list_task_candle_files
from strategy_lab.storage.queue.tasks import get_task
from trading_core.candles.stored import write_stored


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


def test_prepare_wait_uses_injected_clock_and_fails_with_import_running(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    now = [0.0]
    sleeps = []

    def clock():
        return now[0]

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    wait = LockWait(
        timeout_seconds=300,
        poll_seconds=60,
        clock=clock,
        sleep=sleep,
    )
    started = time.monotonic()
    with file_lock(project.data_path / "import.lock"):
        with pytest.raises(SlabError) as info:
            prepare_task(
                project.root,
                project.data_path,
                task.id,
                "sig",
                lock_wait=wait,
            )
    assert info.value.code == "import_running"
    assert info.value.hint
    assert now[0] == pytest.approx(300)
    assert sleeps == [60, 60, 60, 60, 60]
    assert time.monotonic() - started < 2
    stored = get_task(project.data_path, task.id)
    assert stored.configuration is None
    assert list_task_candle_files(project.data_path, task.id) == []


def test_worker_waits_at_pin_and_pins_candles_of_import_that_just_ended(
    tmp_path, monkeypatch
):
    project = make_project(tmp_path)
    task = make_task(project)
    entered = threading.Event()
    original_during_wait = runner_module._Checks.during_wait

    def tracked_during_wait(self):
        entered.set()
        return original_during_wait(self)

    monkeypatch.setattr(runner_module._Checks, "during_wait", tracked_during_wait)
    holder = hold_lock(project.data_path)
    thread, results, errors = run_in_thread(project.root)
    try:
        wait_for(entered.is_set, timeout=120)
        assert get_task(project.data_path, task.id).state == "running"
        assert list_task_candle_files(project.data_path, task.id) == []
        entries = {
            entry.month: entry for entry in list_entries(project.data_path, "alpha")
        }
        old = entries["2025-01"]
        candles = dict(build_months())["2025-01"]
        target = project.data_path / "candles/alpha/2025-01/v2.parquet"
        write_stored(target, candles)
        new_entry = replace(
            old,
            version=2,
            relative_path="candles/alpha/2025-01/v2.parquet",
        )
        replace_months(project.data_path, "alpha", [new_entry])
        assert get_task(project.data_path, task.id).state == "running"
        holder.release.set()
        holder.join(5)
        thread.join(30)
    finally:
        holder.release.set()
        if thread.is_alive():
            thread.join(5)
    assert not thread.is_alive() and not errors, errors
    final = get_task(project.data_path, task.id)
    assert final.state == "done"
    assert results[0]["tasks"][0]["state"] == "done"
    pins = {
        item.month: item for item in list_task_candle_files(project.data_path, task.id)
    }
    assert pins["2025-01"].version == 2
    assert pins["2025-02"].version == 1


def test_worker_waits_at_daily_import(tmp_path):
    project = make_project(tmp_path)
    write_source(project.root)
    (project.data_path / "import_days" / "alpha.txt").unlink()
    task = make_task(project)
    holder = hold_lock(project.data_path)
    thread, results, errors = run_in_thread(project.root)
    try:
        wait_for(
            lambda: get_task(project.data_path, task.id).state == "running",
            timeout=120,
        )
        time.sleep(0.2)
        assert get_task(project.data_path, task.id).state == "running"
        holder.release.set()
        holder.join(5)
        thread.join(30)
    finally:
        holder.release.set()
        if thread.is_alive():
            thread.join(5)
    assert not thread.is_alive() and not errors, errors
    assert get_task(project.data_path, task.id).state == "done"
    assert (project.data_path / "import_days" / "alpha.txt").is_file()
    assert results[0]["warnings"] == []


def test_daily_import_wait_timeout_fails_with_import_running_with_stored_candles(
    tmp_path,
):
    project = make_project(tmp_path)
    (project.data_path / "import_days" / "alpha.txt").unlink()
    task = make_task(project)
    now = [0.0]
    sleeps = []
    warnings = []

    def clock():
        return now[0]

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    wait = LockWait(timeout_seconds=10, poll_seconds=2, clock=clock, sleep=sleep)
    with file_lock(project.data_path / "import.lock"):
        with pytest.raises(SlabError) as info:
            prepare_task(
                project.root,
                project.data_path,
                task.id,
                "sig",
                lock_wait=wait,
                on_warning=warnings.append,
            )
    assert info.value.code == "import_running"
    assert warnings == []
    assert now[0] == pytest.approx(10)
    assert sleeps == [2, 2, 2, 2, 2]
    assert get_task(project.data_path, task.id).configuration is None
