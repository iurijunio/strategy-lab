import subprocess
import sys
import threading
from pathlib import Path

from job_support import make_project, make_task
from manage_support import subprocess_lock
from worker_support import (
    child_result,
    closing_paths,
    lock_attempt_path,
    lock_holder_until,
    start_child,
    stop_child,
    wait_flight,
    wait_for,
)

from strategy_lab.jobs.manage.view import list_jobs, show_job
from strategy_lab.jobs.state.worker_lock import recover_before_command
from strategy_lab.jobs.state.worker_process import start_worker
from strategy_lab.jobs.worker.answer import build_answer, merge_runtimes
from strategy_lab.jobs.worker.runtime import TaskRuntime
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.tasks import change_state, get_task

ROOT = Path(__file__).resolve().parents[2]


def test_query_holding_lock_does_not_stop_worker_from_opening(tmp_path):
    project = make_project(tmp_path)
    marker = lock_attempt_path(project.root)
    holder = lock_holder_until(tmp_path, project.data_path / "worker.lock", marker)
    child = start_child(
        tmp_path,
        "waiting",
        project.root,
        "sig",
        lock_attempt_at=25,
        lock_wait_seconds=30.0,
    )
    try:
        wait_flight(child, marker)
        holder.wait(timeout=30)
        result = child_result(child, timeout=180)
    finally:
        stop_child(child)
        stop_child(holder)
    assert result["ok"] is True
    assert result["answer"]["tasks"] == []


def test_list_and_show_without_running_task_never_touch_lock(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = make_task(project)
    from strategy_lab.platform import file_lock as file_lock_module

    attempts = []
    original = file_lock_module._acquire_once

    def counted(handle):
        attempts.append(1)
        return original(handle)

    monkeypatch.setattr(file_lock_module, "_acquire_once", counted)
    assert list_jobs(project.root)["tasks"][0]["id"] == task.id
    assert show_job(project.root, task.id)["id"] == task.id
    assert attempts == []
    assert not (project.data_path / "worker.lock").exists()


def test_list_and_show_with_running_task_try_lock_once(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = make_task(project)
    assert change_state(project.data_path, task.id, "queued", "running")
    holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    from strategy_lab.platform import file_lock as file_lock_module

    attempts = []
    original = file_lock_module._acquire_once

    def counted(handle):
        attempts.append(1)
        return original(handle)

    monkeypatch.setattr(file_lock_module, "_acquire_once", counted)
    try:
        listed = list_jobs(project.root)
        assert [item["id"] for item in listed["tasks"]] == [task.id]
        assert len(attempts) == 1
        attempts.clear()
        shown = show_job(project.root, task.id)
        assert shown["state"] == "running"
        assert len(attempts) == 1
    finally:
        holder.terminate()
        holder.wait(timeout=10)


def test_task_queued_just_before_lock_release_is_executed(tmp_path):
    project = make_project(tmp_path)
    first = make_task(project)
    paths = closing_paths(project.root)
    child = start_child(
        tmp_path,
        "closing_before",
        project.root,
        "sig",
        closing_gate="before",
    )
    try:
        wait_flight(child, paths["before"])
        assert get_task(project.data_path, first.id).state == "done"
        second = make_task(project)
        paths["release"].write_text("go", encoding="utf-8")
        result = child_result(child, timeout=180)
    finally:
        stop_child(child)
    assert result["ok"] is True
    states = {item["id"]: item["state"] for item in result["answer"]["tasks"]}
    assert states == {first.id: "done", second.id: "done"}
    assert get_task(project.data_path, first.id).state == "done"
    assert get_task(project.data_path, second.id).state == "done"


def test_task_queued_just_after_lock_release_is_executed(tmp_path):
    project = make_project(tmp_path)
    first = make_task(project)
    paths = closing_paths(project.root)
    child = start_child(
        tmp_path,
        "closing_after",
        project.root,
        "sig",
        closing_gate="after",
    )
    try:
        wait_flight(child, paths["after"])
        assert get_task(project.data_path, first.id).state == "done"
        second = make_task(project)
        paths["release"].write_text("go", encoding="utf-8")
        result = child_result(child, timeout=180)
    finally:
        stop_child(child)
    assert result["ok"] is True
    states = {item["id"]: item["state"] for item in result["answer"]["tasks"]}
    assert states == {first.id: "done", second.id: "done"}
    assert get_task(project.data_path, first.id).state == "done"
    assert get_task(project.data_path, second.id).state == "done"


def test_worker_exits_quietly_when_another_holds_lock_after_release(tmp_path):
    project = make_project(tmp_path)
    first = make_task(project)
    paths = closing_paths(project.root)
    child = start_child(
        tmp_path,
        "closing_contended",
        project.root,
        "sig",
        closing_gate="after",
    )
    holder = None
    try:
        wait_flight(child, paths["after"])
        holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
        second = make_task(project)
        paths["release"].write_text("go", encoding="utf-8")
        result = child_result(child, timeout=180)
        assert get_task(project.data_path, second.id).state == "queued"
    finally:
        stop_child(child)
        if holder is not None:
            holder.terminate()
            holder.wait(timeout=10)
    assert result["ok"] is True
    states = {item["id"]: item["state"] for item in result["answer"]["tasks"]}
    assert states == {first.id: "done"}


def test_command_lock_retries_until_holder_releases(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    acquired = threading.Event()
    release = threading.Event()

    def hold():
        with file_lock(project.data_path / "worker.lock"):
            acquired.set()
            release.wait(30)

    thread = threading.Thread(target=hold, daemon=True)
    thread.start()
    assert acquired.wait(10)
    from strategy_lab.platform import file_lock as file_lock_module

    original = file_lock_module._acquire_once
    state = {"failed": 0}

    def releasing(handle):
        ok = original(handle)
        if not ok:
            state["failed"] += 1
            if state["failed"] == 1:
                release.set()
                thread.join(30)
        return ok

    monkeypatch.setattr(file_lock_module, "_acquire_once", releasing)
    try:
        recovered, live = recover_before_command(project.data_path)
    finally:
        release.set()
        thread.join(30)
    assert (recovered, live) == ([], False)
    assert state["failed"] == 1


def test_merge_runtimes_keeps_warnings_from_both_passes(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    first = TaskRuntime(task.id, "channel_breakout", "alpha")
    first.add_warning("source_not_found", "first pass warning")
    second = TaskRuntime(task.id, "channel_breakout", "alpha")
    second.add_warning("window_time_adjusted", "second pass warning")
    merged = {}
    merge_runtimes(merged, {task.id: first})
    merge_runtimes(merged, {task.id: second})
    answer = build_answer(project.data_path, merged)
    codes = [item["code"] for item in answer["warnings"]]
    assert codes == ["source_not_found", "window_time_adjusted"]


def test_stop_ends_only_the_process_it_opened(tmp_path):
    project = make_project(tmp_path, marker=False)
    task = make_task(project)
    other = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        cwd=ROOT,
    )
    with file_lock(project.data_path / "import.lock"):
        handle = start_worker(project.root)
        try:
            wait_for(
                lambda: (
                    getattr(get_task(project.data_path, task.id), "state", None)
                    == "running"
                ),
                timeout=180,
            )
            assert handle.is_alive()
            handle.stop()
            assert handle.is_alive() is False
            assert other.poll() is None
        finally:
            handle.stop()
            if other.poll() is None:
                other.kill()
            other.wait(timeout=10)
