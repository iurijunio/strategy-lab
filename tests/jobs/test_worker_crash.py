import json
from pathlib import Path

import numpy as np
from job_support import make_project, make_task, tree_hashes
from worker_support import start_child, stop_child, wait_for

from strategy_lab.jobs.screen.model import RoundLine
from strategy_lab.jobs.state.resume import resume_task
from strategy_lab.jobs.state.worker_lock import recover_under_worker_lock
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task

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
    clean_folder = clean.data_path / f"tasks/{task_id}"
    crash_folder = crash.data_path / f"tasks/{task_id}"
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

        wait_for(mid_round, timeout=40)
        process.kill()
        process.wait(timeout=10)
        assert process.returncode not in (0, None)
    finally:
        stop_child(process)
    assert get_task(crash.data_path, crash_task.id).state == "running"
    assert recover_under_worker_lock(crash.data_path) == [crash_task.id]
    crashed = get_task(crash.data_path, crash_task.id)
    assert crashed.state == "failed"
    assert crashed.failure_code == "worker_crashed"
    resumed = resume_task(crash.data_path, crash_task.id, "sig")
    assert resumed.state == "queued"
    answer = run_worker(crash.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    assert get_task(crash.data_path, crash_task.id).state == "done"
    assert_same_round_contents(clean, crash, clean_task.id)
    leftovers = list((crash.data_path / f"tasks/{crash_task.id}").glob(".tmp-round-*"))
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
        process.communicate(timeout=60)
        assert process.returncode == 9
    finally:
        stop_child(process)
    rounds = list_rounds(crash.data_path, crash_task.id)
    assert len(rounds) == 1
    assert rounds[0].state == "running"
    assert (rounds[0].summary or {}).get("end_reason") is None
    folder = crash.data_path / f"tasks/{crash_task.id}"
    assert len(list(folder.glob("*.parquet"))) == 2
    assert get_task(crash.data_path, crash_task.id).state == "running"
    assert recover_under_worker_lock(crash.data_path) == [crash_task.id]
    crashed = get_task(crash.data_path, crash_task.id)
    assert crashed.state == "failed"
    assert crashed.failure_code == "worker_crashed"
    resume_task(crash.data_path, crash_task.id, "sig")
    run_worker(crash.root, stream=Quiet(), signature="sig")
    assert get_task(crash.data_path, crash_task.id).state == "done"
    assert_same_round_contents(clean, crash, clean_task.id)
