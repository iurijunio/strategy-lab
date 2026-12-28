import threading
import time

from job_support import INSTRUMENT, STRATEGY_NAME, make_project, result_folder
from manage_support import error_code, subprocess_lock

from strategy_lab.jobs.manage.remove import delete_job
from strategy_lab.jobs.state.worker_lock import recover_before_command
from strategy_lab.storage.queue.family_joins import (
    claim_join,
    list_family_joins,
)
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    delete_task_unless_running,
    get_task,
    update_task,
)

ROUND_KEY = "M1:long:points:stop_multiple:no_signal_exit"


def make_summary():
    return {
        "round_key": ROUND_KEY,
        "end_reason": "limit",
        "tests": 6,
        "discarded_tests": 0,
        "tests_with_good_region": 0,
        "good_region_count": 0,
        "stored_region_count": 0,
        "lines": 0,
        "lines_to_scan": 0,
        "elapsed_seconds": 0.0,
        "last_find_test": None,
        "regions_evaluated": 0,
        "tests_without_acceptable_region": 6,
        "sharpe_count": 0,
        "sharpe_mean": None,
        "sharpe_variance": None,
        "sharpe_best": None,
        "find_count": 0,
    }


def seed_done_task_with_join(project):
    task = create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        total_rounds=1,
    )
    relative = result_folder(project, task.id)
    update_task(
        project.data_path,
        task.id,
        result_folder=relative,
        family_timeframes=("M1",),
    )
    folder = project.data_path / relative
    (folder / "M1").mkdir(parents=True, exist_ok=True)
    (folder / "M1.families.json").write_text("{}\n", encoding="utf-8")
    start_round(project.data_path, task.id, 1, ROUND_KEY)
    record_round_result(
        project.data_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-01-10",
        join_timeframe="M1",
    )
    assert change_state(project.data_path, task.id, "queued", "running")
    assert change_state(project.data_path, task.id, "running", "done")
    return task, folder


def test_delete_removes_family_file_and_queued_join(tmp_path):
    project = make_project(tmp_path)
    task, folder = seed_done_task_with_join(project)
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is True
    assert not folder.exists()
    assert get_task(project.data_path, task.id) is None
    assert list_family_joins(project.data_path, task.id) == []


def test_delete_refuses_while_join_running_then_removes(tmp_path):
    project = make_project(tmp_path)
    task, folder = seed_done_task_with_join(project)
    assert claim_join(project.data_path, task.id, "M1") is not None
    holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:
        error = error_code(delete_job, project.root, task.id)
        assert error.code == "task_state_invalid"
        assert get_task(project.data_path, task.id) is not None
        assert (folder / "M1.families.json").exists()
    finally:
        holder.terminate()
        holder.wait(timeout=10)
    recovered, live = recover_before_command(project.data_path)
    assert (recovered, live) == ([], False)
    assert (folder / "M1.families.json").exists()
    rows = list_family_joins(project.data_path, task.id)
    assert rows[0].state == "failed"
    assert rows[0].failure_code == "worker_crashed"
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert not folder.exists()
    assert get_task(project.data_path, task.id) is None


def test_delete_racing_join_start_has_one_winner(tmp_path):
    for attempt in range(6):
        folder = tmp_path / f"race{attempt}"
        folder.mkdir()
        project = make_project(folder)
        task, _ = seed_done_task_with_join(project)
        barrier = threading.Barrier(2)
        outcomes = {}
        errors = []

        def run_delete():
            try:
                barrier.wait(5)
                outcomes["delete"] = delete_task_unless_running(
                    project.data_path, task.id
                )
            except BaseException as exc:
                errors.append(exc)

        def run_claim():
            try:
                barrier.wait(5)
                claimed = claim_join(project.data_path, task.id, "M1")
                outcomes["claim"] = None if claimed is None else claimed.state
            except BaseException as exc:
                errors.append(exc)

        threads = [
            threading.Thread(target=run_delete),
            threading.Thread(target=run_claim),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        assert not errors, errors
        if outcomes["claim"] == "running":
            assert outcomes["delete"] == "join_running"
            assert get_task(project.data_path, task.id) is not None
            assert list_family_joins(project.data_path, task.id)[0].state == "running"
        else:
            assert outcomes["claim"] is None
            assert outcomes["delete"] == "deleted"
            assert get_task(project.data_path, task.id) is None
            assert list_family_joins(project.data_path, task.id) == []
        time.sleep(0.002)
