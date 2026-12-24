import json
import time

from cli_process_support import (
    TWO_ROUNDS,
    cli_ok,
    run_cli,
    start_worker,
    stop_process,
    wait_for,
)
from job_support import make_project, make_task, result_folder

from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task


def test_cancel_against_task_completion_race(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    delays = [0.0, 0.01, 0.02, 0.04, 0.06, 0.09]
    seen = set()
    for index, delay in enumerate(delays):
        started = cli_ok(project.root, "search", "start", "channel_breakout", "alpha")
        task_id = started["id"]
        worker = start_worker(project.root, 0.03)
        try:
            wait_for(
                lambda: any(
                    row.round_number == 2 and row.state in ("running", "done")
                    for row in list_rounds(project.data_path, task_id)
                ),
                timeout=90,
            )
            if delay:
                time.sleep(delay)
            code, out, err = run_cli(project.root, "jobs", "cancel", str(task_id))
            worker_out, worker_err = worker.communicate(timeout=120)
            assert worker.returncode == 0, worker_err
        finally:
            stop_process(worker)
        final = get_task(project.data_path, task_id)
        assert final is not None
        assert final.state in ("done", "cancelled")
        if code == 0:
            answer = json.loads(out)
            assert answer["pending"] is True or answer["state"] == "cancelled"
            assert final.state == "cancelled"
            seen.add("cancelled")
        else:
            error = json.loads(err.strip().splitlines()[-1])
            assert error["code"] == "task_state_invalid"
            assert error["state"] == final.state
            assert final.state == "done"
            seen.add("done")
    assert seen


def test_delete_against_worker_start_race(tmp_path):
    project = make_project(tmp_path)
    delays = [0.0, 0.002, 0.004, 0.008, 0.015, 0.03]
    outcomes = set()
    for delay in delays:
        task = make_task(project)
        worker = start_worker(project.root, 0.02)
        if delay:
            time.sleep(delay)
        code, out, err = run_cli(project.root, "jobs", "delete", str(task.id))
        try:
            worker_out, worker_err = worker.communicate(timeout=120)
            assert worker.returncode == 0, worker_err
        finally:
            stop_process(worker)
        final = get_task(project.data_path, task.id)
        folder = project.data_path / result_folder(project, task.id)
        if code == 0:
            answer = json.loads(out)
            assert answer["deleted"] is True
            assert final is None
            assert not folder.exists()
            outcomes.add("deleted")
        else:
            error = json.loads(err.strip().splitlines()[-1])
            assert error["code"] == "task_state_invalid"
            assert error["state"] == "running"
            assert final is not None and final.state == "done"
            assert len(list(folder.rglob("*.parquet"))) == 2
            outcomes.add("running")
    assert "deleted" in outcomes or "running" in outcomes
