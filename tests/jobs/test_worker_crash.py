import json
import threading
from pathlib import Path

import numpy as np
from job_support import make_project, make_task, tree_hashes
from worker_support import (
    slow_evaluate,
    start_child,
    stop_child,
    wait_for,
    wait_process,
)

from strategy_lab.jobs.manage.results import export_search_results, search_results
from strategy_lab.jobs.screen.model import RoundLine
from strategy_lab.jobs.state.resume import resume_task
from strategy_lab.jobs.state.worker_lock import worker_session
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import (
    change_state,
    get_task,
    request_task_action,
)

SLOW_SHEET = {
    "last_entry_time": "12:00",
    "forced_close_time": "12:00",
    "stop_points": {"default": {"from": 100, "to": 600, "step": 100}},
}


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def normalized_summary(summary):
    values = dict(summary)
    values.pop("elapsed_seconds", None)
    return values


def assert_same_round_contents(clean, crash, task_id):
    clean_rounds = list_rounds(clean.data_path, task_id)
    crash_rounds = list_rounds(crash.data_path, task_id)
    assert len(clean_rounds) == len(crash_rounds)
    clean_folder = clean.data_path / get_task(clean.data_path, task_id).result_folder
    crash_folder = crash.data_path / get_task(crash.data_path, task_id).result_folder
    for left, right in zip(clean_rounds, crash_rounds):
        assert left.state == right.state == "done"
        assert left.round_key == right.round_key
        assert normalized_summary(left.summary) == normalized_summary(right.summary)
        stored_left = read_round(clean_folder, left.round_key)
        stored_right = read_round(crash_folder, right.round_key)
        assert stored_left.columns == stored_right.columns
        assert stored_left.lines == stored_right.lines
        assert np.array_equal(stored_left.line_of_region, stored_right.line_of_region)
        for name in stored_left.columns:
            assert np.array_equal(
                stored_left.regions[name], stored_right.regions[name]
            ), name
    assert tree_hashes(clean_folder) == tree_hashes(crash_folder)


def test_crash_mid_round_resume_matches_clean_search(tmp_path):
    clean = make_project(tmp_path, sheet=SLOW_SHEET, name="clean")
    crash = make_project(tmp_path, sheet=SLOW_SHEET, name="crash")
    clean_task = make_task(clean)
    crash_task = make_task(crash)
    answer = run_worker(clean.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    process = start_child(tmp_path, "crash_mid_round", crash.root, "sig", delay=0.03)
    try:

        def mid_round():
            rounds = list_rounds(crash.data_path, crash_task.id)
            if not rounds or rounds[0].state != "running":
                return False
            summary = rounds[0].summary or {}
            return summary.get("tests", 0) and summary.get("tests") >= 2

        wait_process(process, mid_round, timeout=180)
        process.kill()
        process.wait(timeout=30)
        assert process.returncode not in (0, None)
    finally:
        stop_child(process)
    assert get_task(crash.data_path, crash_task.id).state == "running"
    with worker_session(crash.data_path) as recovered:
        assert recovered == [crash_task.id]
    crashed = get_task(crash.data_path, crash_task.id)
    assert crashed.state == "failed"
    assert crashed.failure_code == "worker_crashed"
    resumed = resume_task(crash.data_path, crash_task.id, "sig")
    assert resumed.state == "queued"
    answer = run_worker(crash.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    assert get_task(crash.data_path, crash_task.id).state == "done"
    assert_same_round_contents(clean, crash, clean_task.id)
    assert (
        search_results(clean.root, clean_task.id)["lines"]
        == search_results(crash.root, crash_task.id)["lines"]
    )
    clean_export = tmp_path / "clean.csv"
    crash_export = tmp_path / "crash.csv"
    export_search_results(clean.root, clean_task.id, clean_export)
    export_search_results(crash.root, crash_task.id, crash_export)
    assert clean_export.read_bytes() == crash_export.read_bytes()
    leftovers = list(
        (
            crash.data_path / get_task(crash.data_path, crash_task.id).result_folder
        ).rglob(".tmp-round-*")
    )
    assert leftovers == []


def test_crash_between_files_and_sqlite_record_redoes_round(tmp_path):
    clean = make_project(tmp_path, name="clean")
    crash = make_project(tmp_path, name="crash")
    clean_task = make_task(clean)
    crash_task = make_task(crash)
    answer = run_worker(clean.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    process = start_child(
        tmp_path,
        "crash_before_record",
        crash.root,
        "sig",
        crash_before_record=True,
    )
    try:
        process.communicate(timeout=180)
        assert process.returncode == 9
    finally:
        stop_child(process)
    rounds = list_rounds(crash.data_path, crash_task.id)
    assert len(rounds) == 1
    assert rounds[0].state == "running"
    assert (rounds[0].summary or {}).get("end_reason") is None
    folder = crash.data_path / get_task(crash.data_path, crash_task.id).result_folder
    assert len(list(folder.rglob("*.parquet"))) == 2
    assert get_task(crash.data_path, crash_task.id).state == "running"
    with worker_session(crash.data_path) as recovered:
        assert recovered == [crash_task.id]
    crashed = get_task(crash.data_path, crash_task.id)
    assert crashed.state == "failed"
    assert crashed.failure_code == "worker_crashed"
    resume_task(crash.data_path, crash_task.id, "sig")
    run_worker(crash.root, stream=Quiet(), signature="sig")
    assert get_task(crash.data_path, crash_task.id).state == "done"
    assert_same_round_contents(clean, crash, clean_task.id)


def test_worker_reports_recovered_failed_and_cancelled_tasks(tmp_path):
    project = make_project(tmp_path)
    failed = make_task(project)
    assert change_state(project.data_path, failed.id, "queued", "running")
    cancelled = make_task(project)
    assert change_state(project.data_path, cancelled.id, "queued", "running")
    assert request_task_action(project.data_path, cancelled.id, "cancel")
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["recovered"] == [
        {"id": failed.id, "state": "failed", "failure_code": "worker_crashed"},
        {"id": cancelled.id, "state": "cancelled", "failure_code": None},
    ]
    assert answer["tasks"] == []
    assert get_task(project.data_path, failed.id).state == "failed"
    assert get_task(project.data_path, cancelled.id).state == "cancelled"


def test_resumed_recovered_task_keeps_original_recovered_entry(tmp_path, monkeypatch):
    project = make_project(
        tmp_path,
        sheet={
            "last_entry_time": "09:30",
            "forced_close_time": "09:30",
            "stop_points": {"default": {"from": 100, "to": 700, "step": 100}},
        },
    )
    recovered = make_task(project)
    assert change_state(project.data_path, recovered.id, "queued", "running")
    blocker = make_task(project)
    slow_evaluate(monkeypatch, delay=0.15)
    results = []
    errors = []

    def target():
        try:
            results.append(run_worker(project.root, stream=Quiet(), signature="sig"))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    wait_for(
        lambda: get_task(project.data_path, recovered.id).state == "failed",
        timeout=60,
    )
    assert resume_task(project.data_path, recovered.id, "sig").state == "queued"
    thread.join(180)
    assert not thread.is_alive() and not errors, errors
    assert get_task(project.data_path, blocker.id).state == "done"
    assert get_task(project.data_path, recovered.id).state == "done"
    assert results[0]["recovered"] == [
        {"id": recovered.id, "state": "failed", "failure_code": "worker_crashed"}
    ]
    assert [item["id"] for item in results[0]["tasks"]] == sorted(
        [blocker.id, recovered.id]
    )
