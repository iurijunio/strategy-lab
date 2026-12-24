import threading

import numpy as np
import pytest
from job_support import make_project, make_task
from worker_support import slow_evaluate, wait_for

from strategy_lab.errors import SlabError
from strategy_lab.jobs.prepare import setup
from strategy_lab.jobs.prepare.setup import prepare_task
from strategy_lab.jobs.worker import runner
from strategy_lab.jobs.worker.candles import CandlePool
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.platform import hardware
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import change_state, get_task
from trading_core.contracts.strategy import Strategy
from trading_core.strategies.channel_breakout import strategy as real_strategy


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def run_in_thread(root, signature="sig"):
    results = []
    errors = []

    def target():
        try:
            results.append(run_worker(root, stream=Quiet(), signature=signature))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread, results, errors


def test_memory_limit_fails_task_started_last_and_releases_it(tmp_path, monkeypatch):
    project = make_project(
        tmp_path,
        device={"max_parallel_jobs": 2, "max_memory_mb": 64},
    )
    first = make_task(project)
    second = make_task(project)
    calls = {"count": 0}

    def memory_reader():
        calls["count"] += 1
        if calls["count"] == 1:
            return 100 * 1024 * 1024
        return 1024 * 1024

    monkeypatch.setattr(hardware, "process_memory_bytes", memory_reader)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    one = get_task(project.data_path, first.id)
    two = get_task(project.data_path, second.id)
    assert one.state == "done"
    assert two.state == "failed"
    assert two.failure_code == "memory_limit"
    states = {item["id"]: item["state"] for item in answer["tasks"]}
    assert states == {first.id: "done", second.id: "failed"}


def test_memory_limit_stops_worker_and_leaves_other_task_queued(tmp_path, monkeypatch):
    project = make_project(
        tmp_path,
        device={"max_parallel_jobs": 1, "max_memory_mb": 1},
    )
    first = make_task(project)
    second = make_task(project)
    monkeypatch.setattr(hardware, "process_memory_bytes", lambda: 100 * 1024 * 1024)
    with pytest.raises(SlabError) as info:
        run_worker(project.root, stream=Quiet(), signature="sig")
    assert info.value.code == "memory_limit"
    assert info.value.message and info.value.hint
    assert get_task(project.data_path, first.id).failure_code == "memory_limit"
    assert get_task(project.data_path, second.id).state == "queued"


def test_worker_checks_code_signature_again(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    assert change_state(project.data_path, task.id, "queued", "running")
    setup = prepare_task(
        project.root, project.data_path, task.id, "old", checkpoint=lambda: None
    )
    assert setup.task.code_signature == "old"
    assert change_state(project.data_path, task.id, "running", "failed")
    assert change_state(project.data_path, task.id, "failed", "queued")
    answer = run_worker(project.root, stream=Quiet(), signature="new")
    final = get_task(project.data_path, task.id)
    assert final.state == "failed"
    assert final.failure_code == "code_changed"
    assert answer["tasks"][0]["failure_code"] == "code_changed"


def test_memory_limit_fails_running_task_and_releases_its_memory(tmp_path, monkeypatch):
    project = make_project(
        tmp_path,
        device={"max_parallel_jobs": 1, "max_memory_mb": 64},
    )
    task = make_task(project)
    slow_evaluate(monkeypatch, delay=0.1)
    over = {"on": False}

    def memory_reader():
        if over["on"]:
            return 100 * 1024 * 1024
        return 1024 * 1024

    monkeypatch.setattr(hardware, "process_memory_bytes", memory_reader)
    released = []
    original_release = CandlePool.release

    def release(self, key):
        released.append(key)
        original_release(self, key)
        over["on"] = False

    monkeypatch.setattr(CandlePool, "release", release)
    thread, results, errors = run_in_thread(project.root)
    wait_for(
        lambda: any(
            row.state == "running" for row in list_rounds(project.data_path, task.id)
        ),
        timeout=40,
    )
    over["on"] = True
    thread.join(timeout=40)
    assert not thread.is_alive() and not errors, errors
    final = get_task(project.data_path, task.id)
    assert final.state == "failed"
    assert final.failure_code == "memory_limit"
    assert released
    assert results[0]["status"] == "ok"
    assert results[0]["tasks"][0]["failure_code"] == "memory_limit"
    folder = project.data_path / final.result_folder
    assert list(folder.rglob("*.parquet")) == []


def test_unexpected_error_fails_only_that_task(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    first = make_task(project)
    second = make_task(project)
    original = runner.prepare_round
    calls = {"count": 0}

    def failing(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("boom")
        return original(*args, **kwargs)

    monkeypatch.setattr(runner, "prepare_round", failing)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    one = get_task(project.data_path, first.id)
    two = get_task(project.data_path, second.id)
    assert one.state == "failed"
    assert one.failure_code == "internal_error"
    assert "boom" in (one.failure_message or "")
    assert two.state == "done"
    states = {item["id"]: item["state"] for item in answer["tasks"]}
    assert states == {first.id: "failed", second.id: "done"}


def test_worker_refuses_strategy_without_thread_safety_reason(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = make_task(project)

    def bad_signal(
        open_,
        high,
        low,
        close,
        volume,
        tick,
        point,
        channel_period,
        offset_ticks,
        min_width_points,
    ):
        size = close.shape[0]
        return np.zeros(size, dtype=np.bool_), np.zeros(size, dtype=np.bool_)

    from numba import njit

    bad = Strategy(
        name="channel_breakout",
        label="Bad",
        params=real_strategy.params,
        warmup=real_strategy.warmup,
        signal=njit(bad_signal),
    )
    monkeypatch.setattr(setup.strategy_registry, "get_strategy", lambda name: bad)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    final = get_task(project.data_path, task.id)
    assert final.state == "failed"
    assert final.failure_code == "strategy_invalid"
    assert "nogil" in (final.failure_message or "")
    assert answer["tasks"][0]["failure_code"] == "strategy_invalid"


def test_control_task_cancelled_during_preparation_cancels_task(tmp_path, monkeypatch):
    from strategy_lab.jobs.state.control import TaskCancelled as ControlTaskCancelled

    project = make_project(tmp_path)
    task = make_task(project)

    def cancel_prepare(*args, **kwargs):
        raise ControlTaskCancelled()

    monkeypatch.setattr(runner, "prepare_task", cancel_prepare)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    final = get_task(project.data_path, task.id)
    assert final.state == "cancelled"
    assert final.failure_code is None
    assert answer["tasks"][0]["state"] == "cancelled"
