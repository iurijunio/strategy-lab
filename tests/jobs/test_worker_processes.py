import os
import signal
import threading

import pytest
from job_support import make_project, make_task
from worker_support import (
    child_result,
    flight_paths,
    start_child,
    stop_child,
    wait_flight,
    wait_for,
)

from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.mining.search import search_round
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task

SLOW_SHEET = {
    "last_entry_time": "12:00",
    "forced_close_time": "12:00",
    "stop_points": {"default": {"from": 100, "to": 600, "step": 100}},
}


def test_second_real_worker_process_is_refused(tmp_path):
    project = make_project(tmp_path, sheet=SLOW_SHEET)
    task = make_task(project)
    paths = flight_paths(project.root)
    holder = start_child(tmp_path, "holder", project.root, "sig", gate=True)
    try:
        wait_flight(holder, paths["ready"])
        contender = start_child(tmp_path, "contender", project.root, "sig")
        try:
            refused = child_result(contender, timeout=180)
        finally:
            stop_child(contender)
        assert refused["ok"] is False
        assert refused["code"] == "worker_running"
        assert refused["message"]
        assert not paths["release"].exists()
        paths["release"].write_text("go", encoding="utf-8")
        held = child_result(holder, timeout=180)
        assert held["ok"] is True
        assert held["answer"]["tasks"][0]["state"] == "done"
    finally:
        stop_child(holder)
    assert get_task(project.data_path, task.id).state == "done"


def test_ctrl_c_marks_running_task_failed_without_partial_files(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    paths = flight_paths(project.root)
    process = start_child(
        tmp_path, "interrupt", project.root, "sig", interrupt=True, gate=True
    )
    try:
        wait_flight(process, paths["ready"])
        wait_flight(process, paths["joining"])
        assert not paths["release"].exists()
        paths["release"].write_text("go", encoding="utf-8")
        result = child_result(process, timeout=120)
    finally:
        stop_child(process)
    assert result["ok"] is False
    assert result["code"] == "worker_interrupted"
    final = get_task(project.data_path, task.id)
    assert final.state == "failed"
    assert final.failure_code == "worker_interrupted"
    folder = project.data_path / final.result_folder
    assert list(folder.rglob("*.parquet")) == []
    assert list(folder.rglob(".tmp-round-*")) == []
    rounds = list_rounds(project.data_path, task.id)
    assert all(row.state != "done" for row in rounds)


@pytest.mark.skipif(os.name == "nt", reason="real SIGINT delivery needs POSIX")
def test_real_sigint_marks_running_task_failed_without_partial_files(tmp_path):
    project = make_project(tmp_path, sheet=SLOW_SHEET)
    task = make_task(project)
    paths = flight_paths(project.root)
    process = start_child(tmp_path, "sigint", project.root, "sig", gate=True)
    try:
        wait_flight(process, paths["ready"])
        process.send_signal(signal.SIGINT)
        wait_flight(process, paths["joining"])
        assert not paths["release"].exists()
        paths["release"].write_text("go", encoding="utf-8")
        result = child_result(process, timeout=120)
    finally:
        stop_child(process)
    assert result["ok"] is False
    assert result["code"] == "worker_interrupted"
    final = get_task(project.data_path, task.id)
    assert final.state == "failed"
    assert final.failure_code == "worker_interrupted"
    folder = project.data_path / final.result_folder
    assert list(folder.rglob("*.parquet")) == []
    assert list(folder.rglob(".tmp-round-*")) == []
    assert all(row.state != "done" for row in list_rounds(project.data_path, task.id))


def test_worker_takes_a_new_request_while_running(tmp_path, monkeypatch):
    project = make_project(tmp_path, sheet=SLOW_SHEET)
    first = make_task(project)
    entered = threading.Event()
    release = threading.Event()
    original_evaluate = search_round.evaluate_test

    def held_evaluate(prepared, positions):
        entered.set()
        if not release.wait(120):
            raise RuntimeError("test did not release the round")
        return original_evaluate(prepared, positions)

    monkeypatch.setattr(search_round, "evaluate_test", held_evaluate)
    results = []
    errors = []

    def target():
        try:
            results.append(run_worker(project.root, stream=_Quiet(), signature="sig"))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    try:
        wait_for(entered.is_set, timeout=120)
        second = make_task(project)
    finally:
        release.set()
        thread.join(timeout=120)
    assert not thread.is_alive() and not errors, errors
    assert results
    assert get_task(project.data_path, first.id).state == "done"
    assert get_task(project.data_path, second.id).state == "done"


class _Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass
