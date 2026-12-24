import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from strategy_lab.jobs.screen.model import RoundLine
from strategy_lab.jobs.worker import candles as candles_module
from strategy_lab.jobs.worker.candles import CandlePool
from strategy_lab.jobs.worker.files import directory_size
from strategy_lab.jobs.worker.memory import memory_limit_bytes, over_memory_limit
from strategy_lab.jobs.worker.runtime import TaskRuntime
from strategy_lab.storage.queue.tasks import create_task, update_task


def pinned(signature="sig", cut="2025-01-28T00:00:00"):
    return SimpleNamespace(
        instrument="alpha",
        signature=signature,
        cut=datetime.fromisoformat(cut),
        price_scale=1,
        timezone="UTC",
        clock_offset_minutes=0,
        candles=object(),
    )


def make_pinned_tasks(data_path):
    first = create_task(data_path, "search", "strategy", "alpha")
    second = create_task(data_path, "search", "strategy", "alpha")
    for task in (first, second):
        update_task(
            data_path,
            task.id,
            candle_signature="sig",
            holdout_cut="2025-01-28T00:00:00",
        )
    return first, second


def test_candle_pool_shares_and_releases(tmp_path, monkeypatch):
    calls = []

    def fake_read(data_path, task_id):
        calls.append(task_id)
        return pinned()

    monkeypatch.setattr(candles_module, "read_task_candles", fake_read)
    first, second = make_pinned_tasks(tmp_path)
    from strategy_lab.storage.queue.tasks import get_task

    first = get_task(tmp_path, first.id)
    second = get_task(tmp_path, second.id)
    pool = CandlePool()
    assert pool.size == 0
    key1, shared1 = pool.acquire(tmp_path, first)
    key2, shared2 = pool.acquire(tmp_path, second)
    assert key1 == key2
    assert shared1 is shared2
    assert calls == [first.id]
    assert pool.size == 1
    assert pool.references(key1) == 2
    pool.release(key1)
    assert pool.references(key1) == 1
    assert pool.size == 1
    pool.release(key1)
    assert pool.size == 0
    assert pool.references(key1) == 0
    pool.acquire(tmp_path, second)
    assert calls == [first.id, second.id]


def test_candle_pool_separates_cut_and_instrument(tmp_path, monkeypatch):
    monkeypatch.setattr(
        candles_module,
        "read_task_candles",
        lambda path, task_id: pinned(),
    )
    first, second = make_pinned_tasks(tmp_path)
    update_task(tmp_path, second.id, holdout_cut="2025-02-28T00:00:00")
    from strategy_lab.storage.queue.tasks import get_task

    pool = CandlePool()
    key1, _ = pool.acquire(tmp_path, get_task(tmp_path, first.id))
    key2, _ = pool.acquire(tmp_path, get_task(tmp_path, second.id))
    assert key1 != key2
    assert pool.size == 2
    pool.release(key1)
    pool.release(key2)
    assert pool.size == 0


def test_memory_limit_uses_binary_megabytes(monkeypatch):
    from strategy_lab.platform import hardware

    assert memory_limit_bytes(3) == 3 * 1024 * 1024
    monkeypatch.setattr(hardware, "process_memory_bytes", lambda: 10 * 1024 * 1024)
    assert over_memory_limit(10) is False
    assert over_memory_limit(9) is True
    monkeypatch.setattr(hardware, "process_memory_bytes", lambda: 10 * 1024 * 1024 + 1)
    assert over_memory_limit(10) is True


def test_memory_error_uses_the_triggering_bytes(tmp_path, monkeypatch):
    import threading

    from strategy_lab.errors import SlabError
    from strategy_lab.jobs.worker.context import WorkerContext
    from strategy_lab.jobs.worker.memory import memory_error
    from strategy_lab.jobs.worker.runner import _Checks
    from strategy_lab.platform import hardware
    from strategy_lab.storage.queue.tasks import change_state, create_task

    monkeypatch.setattr(
        hardware,
        "process_memory_bytes",
        lambda: (_ for _ in ()).throw(AssertionError("must not measure again")),
    )
    error = memory_error(224, 230 * 1024 * 1024)
    assert error.code == "memory_limit"
    assert "230.0 MB" in error.message
    assert "224 MB" in error.message
    task = create_task(tmp_path, "search", "strategy", "alpha")
    assert change_state(tmp_path, task.id, "queued", "running")
    context = WorkerContext(
        root=tmp_path,
        data_path=tmp_path,
        signature="sig",
        pool=None,
        candles=None,
        signal_cache_mb=0,
        max_memory_mb=224,
        shutdown=threading.Event(),
        on_change=lambda: None,
        prepare_lock=threading.Lock(),
    )
    runtime = TaskRuntime(task.id, "strategy", "alpha")
    runtime.memory_failure.set()
    runtime.update(memory_failure_bytes=230 * 1024 * 1024)
    with pytest.raises(SlabError) as info:
        _Checks(context, runtime, task.id)()
    assert info.value.code == "memory_limit"
    assert "230.0 MB" in info.value.message
    assert "224 MB" in info.value.message


def test_directory_size_ignores_missing_and_sums_files(tmp_path):
    assert directory_size(tmp_path / "missing") == 0
    folder = tmp_path / "folder"
    (folder / "sub").mkdir(parents=True)
    (folder / "a").write_bytes(b"x" * 10)
    (folder / "sub" / "b").write_bytes(b"y" * 5)
    assert directory_size(folder) == 15


def test_runtime_elapsed_and_estimate_from_round_times():
    runtime = TaskRuntime(1, "channel_breakout", "alpha")
    runtime.update(
        state="running",
        result_folder="searches/alpha/channel_breakout/0001_2026-12-24",
        total_rounds=4,
        tests_ceiling=1000,
        min_fr=5.0,
    )
    now = time.monotonic()
    runtime.round_started = now - 2.5
    screen = runtime.snapshot(
        now=now, folder_bytes=10, memory_bytes=20, memory_limit_mb=1024
    )
    assert screen.elapsed_seconds == pytest.approx(2.5)
    assert screen.estimate_seconds is None
    assert screen.strategy == "channel_breakout"
    assert screen.instrument == "alpha"
    runtime.round_started = None
    runtime.add_finished_round(RoundLine(1, 100, 3, 10.0, "limit"))
    runtime.round_started = now - 4.0
    screen = runtime.snapshot(
        now=now, folder_bytes=10, memory_bytes=20, memory_limit_mb=1024
    )
    assert screen.elapsed_seconds == pytest.approx(14.0)
    assert screen.estimate_seconds == pytest.approx(10.0 * 3 - 4.0)
    runtime.update(state="paused")
    runtime.round_started = None
    screen = runtime.snapshot(
        now=now + 100, folder_bytes=10, memory_bytes=20, memory_limit_mb=1024
    )
    assert screen.elapsed_seconds == pytest.approx(10.0)
    assert screen.estimate_seconds == pytest.approx(30.0)
    assert screen.state == "paused"
    assert screen.current_round is None
