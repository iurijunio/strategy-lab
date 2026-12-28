import threading
import time

import pytest
from job_support import make_project, make_task
from join_support import Quiet, ROOT, seed_task_with_joins

from strategy_lab.jobs.state.worker_lock import worker_session
from strategy_lab.jobs.worker import joins as joins_module
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.platform import hardware
from strategy_lab.storage.queue.family_joins import list_family_joins
from strategy_lab.storage.queue.tasks import get_task
from strategy_lab.storage.queue.task_refs import list_running_join_refs


def test_completed_search_joins_families_automatically(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    rows = list_family_joins(project.data_path, task.id)
    assert len(rows) == 1
    assert rows[0].state == "ready"
    assert rows[0].min_equal_trades == 0.7
    assert rows[0].family_count is not None
    folder = project.data_path / get_task(project.data_path, task.id).result_folder
    assert (folder / "M1.families.json").is_file()


@pytest.mark.parametrize("task_state", ["paused", "failed", "cancelled"])
def test_queued_join_runs_after_search_stops(tmp_path, monkeypatch, task_state):
    project = make_project(tmp_path)
    task = seed_task_with_joins(project, task_state=task_state)
    calls = []

    def fake_build(
        data_path, task_id, timeframe, *, min_equal_trades, cores=1, stop_check=None
    ):
        calls.append((task_id, timeframe, min_equal_trades))
        return {"timeframe": timeframe, "lines": 2, "families": 1, "file": ""}

    monkeypatch.setattr(joins_module, "build_families", fake_build)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"] == []
    assert calls == [(task.id, "M1", 0.7)]
    row = list_family_joins(project.data_path, task.id)[0]
    assert (row.state, row.line_count, row.family_count) == ("ready", 2, 1)


def test_low_memory_fails_queued_join_and_next_search_runs(tmp_path, monkeypatch):
    project = make_project(tmp_path, device={"max_memory_mb": 64})
    task = seed_task_with_joins(project)
    next_task = make_task(project)
    calls = {"count": 0}
    original = hardware.process_memory_bytes

    def memory_reader():
        calls["count"] += 1
        if calls["count"] == 1:
            return 100 * 1024 * 1024
        return 1024 * 1024

    monkeypatch.setattr(hardware, "process_memory_bytes", memory_reader)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    row = list_family_joins(project.data_path, task.id)[0]
    assert row.state == "failed"
    assert row.failure_code == "memory_limit"
    assert row.failure_message
    assert get_task(project.data_path, task.id).state == "done"
    assert get_task(project.data_path, next_task.id).state == "done"
    states = {item["id"]: item["state"] for item in answer["tasks"]}
    assert states == {next_task.id: "done"}
    assert original is not None


def test_low_memory_stops_running_join_before_search_fails(tmp_path, monkeypatch):
    project = make_project(tmp_path, device={"max_memory_mb": 64})
    task = seed_task_with_joins(project)
    next_task = make_task(project)
    started = threading.Event()
    finish = threading.Event()
    over = {"on": False}

    def fake_build(
        data_path, task_id, timeframe, *, min_equal_trades, cores=1, stop_check=None
    ):
        started.set()
        try:
            while not finish.is_set():
                if stop_check is not None:
                    stop_check()
                time.sleep(0.01)
        except BaseException:
            over["on"] = False
            raise
        return {"timeframe": timeframe, "lines": 1, "families": 1, "file": ""}

    def memory_reader():
        if over["on"]:
            return 100 * 1024 * 1024
        return 1024 * 1024

    monkeypatch.setattr(joins_module, "build_families", fake_build)
    monkeypatch.setattr(hardware, "process_memory_bytes", memory_reader)
    results = []
    errors = []

    def run():
        try:
            results.append(run_worker(project.root, stream=Quiet(), signature="sig"))
        except BaseException as exc:
            errors.append(exc)
        finally:
            finish.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert started.wait(20)
    over["on"] = True
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        row = list_family_joins(project.data_path, task.id)[0]
        if row.state == "failed":
            break
        time.sleep(0.02)
    over["on"] = False
    finish.set()
    thread.join(30)
    assert not thread.is_alive() and not errors, errors
    row = list_family_joins(project.data_path, task.id)[0]
    assert row.state == "failed"
    assert row.failure_code == "memory_limit"
    assert get_task(project.data_path, task.id).state == "done"
    assert get_task(project.data_path, next_task.id).state == "done"


def test_join_does_not_take_max_parallel_jobs_slot(tmp_path, monkeypatch):
    project = make_project(
        tmp_path,
        device={"max_parallel_jobs": 1, "max_memory_mb": 4096},
    )
    join_task = seed_task_with_joins(project)
    search_task = make_task(project)
    started = threading.Event()
    release = threading.Event()
    seen = []

    def fake_build(
        data_path, task_id, timeframe, *, min_equal_trades, cores=1, stop_check=None
    ):
        seen.append((task_id, timeframe))
        if task_id == join_task.id:
            started.set()
            release.wait(30)
        return {"timeframe": timeframe, "lines": 1, "families": 1, "file": ""}

    monkeypatch.setattr(joins_module, "build_families", fake_build)
    results = []
    errors = []

    def run():
        try:
            results.append(run_worker(project.root, stream=Quiet(), signature="sig"))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert started.wait(30)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if get_task(project.data_path, search_task.id).state == "done":
            break
        time.sleep(0.02)
    assert get_task(project.data_path, search_task.id).state == "done"
    assert list_family_joins(project.data_path, join_task.id)[0].state == "running"
    release.set()
    thread.join(60)
    assert not thread.is_alive() and not errors, errors
    assert seen[0] == (join_task.id, "M1")
    assert get_task(project.data_path, search_task.id).state == "done"
    assert list_family_joins(project.data_path, join_task.id)[0].state == "ready"
    assert results[0]["tasks"][0]["id"] == search_task.id
