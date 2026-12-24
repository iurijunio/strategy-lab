import json

from cli_process_support import (
    TWO_ROUNDS,
    cli_ok,
    run_cli,
    start_worker,
    stop_process,
    wait_for,
)
from job_support import make_project, result_folder

from strategy_lab.storage.queue.attempts import list_attempts
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task, list_tasks


def test_cli_small_search_full_flow_and_attempts_after_delete(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    started = cli_ok(project.root, "search", "start", "channel_breakout", "alpha")
    task_id = started["id"]
    assert started["state"] == "queued"
    assert "slab worker" in json.dumps(started)
    paused = cli_ok(project.root, "jobs", "pause", str(task_id))
    assert paused["state"] == "paused"
    resumed = cli_ok(project.root, "jobs", "resume", str(task_id))
    assert resumed["state"] == "queued"

    worker = start_worker(project.root, 0.04)
    try:
        wait_for(
            lambda: any(
                row.state == "running"
                for row in list_rounds(project.data_path, task_id)
            )
        )
        pending = cli_ok(project.root, "jobs", "pause", str(task_id))
        assert pending["state"] == "running"
        assert pending["pending"] is True
        out, err = worker.communicate(timeout=120)
        assert worker.returncode == 0, err
        answer = json.loads(out)
        assert answer["tasks"][0]["state"] == "paused"
    finally:
        stop_process(worker)
    paused_task = get_task(project.data_path, task_id)
    assert paused_task.state == "paused"
    assert [row.state for row in list_rounds(project.data_path, task_id)] == ["done"]
    intermediate = cli_ok(
        project.root, "search", "results", str(task_id), "--page-size", "100"
    )
    assert intermediate["rounds_finished"] == 1
    assert intermediate["rounds_total"] == 2
    assert intermediate["lines"]

    assert cli_ok(project.root, "jobs", "resume", str(task_id))["state"] == "queued"
    finished = cli_ok(project.root, "worker", delay=None)
    assert finished["tasks"][0]["state"] == "done"
    assert get_task(project.data_path, task_id).state == "done"
    results = cli_ok(
        project.root, "search", "results", str(task_id), "--page-size", "100"
    )
    assert results["rounds_finished"] == 2
    assert results["lines"]
    target = tmp_path / "export.csv"
    exported = cli_ok(project.root, "search", "export", str(task_id), str(target))
    assert exported["lines"] == results["total_lines"]
    assert target.is_file()

    cancelling = cli_ok(project.root, "search", "start", "channel_breakout", "alpha")
    cancel_id = cancelling["id"]
    worker2 = start_worker(project.root, 0.04)
    try:
        wait_for(
            lambda: any(
                row.state == "running"
                for row in list_rounds(project.data_path, cancel_id)
            )
        )
        cancel = cli_ok(project.root, "jobs", "cancel", str(cancel_id))
        assert cancel["state"] == "running"
        assert cancel["pending"] is True
        out, err = worker2.communicate(timeout=120)
        assert worker2.returncode == 0, err
        assert json.loads(out)["tasks"][0]["state"] == "cancelled"
    finally:
        stop_process(worker2)
    assert get_task(project.data_path, cancel_id).state == "cancelled"
    cancel_folder = project.data_path / get_task(project.data_path, cancel_id).result_folder
    assert list(cancel_folder.rglob("*.parquet")) == []
    assert all(row.state != "done" for row in list_rounds(project.data_path, cancel_id))

    attempts_before = cli_ok(project.root, "attempts", "list")
    assert attempts_before["total"] == 2
    deleted = cli_ok(project.root, "jobs", "delete", str(task_id))
    assert deleted["deleted"] is True
    assert deleted["attempts_kept"] is True
    assert get_task(project.data_path, task_id) is None
    assert not (project.data_path / result_folder(project, task_id)).exists()
    attempts_after = cli_ok(
        project.root, "attempts", "list", "--strategy", "channel_breakout"
    )
    assert attempts_after["total"] == 2
    assert all(item["task_id"] == task_id for item in attempts_after["attempts"])
    assert all(row.task_id == task_id for row in list_attempts(project.data_path))


def test_cli_several_requests_enter_queue_in_order(tmp_path):
    project = make_project(tmp_path)
    ids = []
    for _ in range(3):
        answer = cli_ok(project.root, "search", "start", "channel_breakout", "alpha")
        ids.append(answer["id"])
    listed = cli_ok(project.root, "jobs", "list")
    assert [item["id"] for item in listed["tasks"]] == ids
    assert [item["state"] for item in listed["tasks"]] == ["queued"] * 3
    answer = cli_ok(project.root, "worker")
    assert [item["id"] for item in answer["tasks"]] == sorted(ids)
    assert [item["state"] for item in answer["tasks"]] == ["done"] * 3
    assert [task.id for task in list_tasks(project.data_path)] == ids
    assert all(task.state == "done" for task in list_tasks(project.data_path))


def test_killed_worker_show_resume_and_worker_finish_the_search(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    started = cli_ok(project.root, "search", "start", "channel_breakout", "alpha")
    task_id = started["id"]
    worker = start_worker(project.root, 0.08)
    try:
        wait_for(
            lambda: (
                any(
                    row.state == "running"
                    for row in list_rounds(project.data_path, task_id)
                )
                and get_task(project.data_path, task_id).state == "running"
            )
        )
        worker.kill()
        worker.wait(timeout=15)
        assert worker.returncode not in (0, None)
    finally:
        stop_process(worker)
    assert get_task(project.data_path, task_id).state == "running"
    shown = cli_ok(project.root, "jobs", "show", str(task_id))
    assert shown["state"] == "failed"
    assert shown["failure_code"] == "worker_crashed"
    resumed = cli_ok(project.root, "jobs", "resume", str(task_id))
    assert resumed["state"] == "queued"
    answer = cli_ok(project.root, "worker")
    assert answer["tasks"][0]["state"] == "done"
    final = get_task(project.data_path, task_id)
    assert final.state == "done"
    rounds = list_rounds(project.data_path, task_id)
    assert [row.state for row in rounds] == ["done", "done"]
    folder = project.data_path / get_task(project.data_path, task_id).result_folder
    assert len(list(folder.rglob("*.parquet"))) == 4
    assert list(folder.rglob(".tmp-round-*")) == []
    results = cli_ok(project.root, "search", "results", str(task_id))
    assert results["rounds_finished"] == 2
    assert results["lines"]


def test_deleted_attempt_never_comes_back_after_resume(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    started = cli_ok(project.root, "search", "start", "channel_breakout", "alpha")
    task_id = started["id"]
    worker = start_worker(project.root, 0.08)
    try:
        wait_for(
            lambda: any(
                row.round_number == 2 and row.state == "running"
                for row in list_rounds(project.data_path, task_id)
            ),
            timeout=90,
        )
        worker.kill()
        worker.wait(timeout=15)
    finally:
        stop_process(worker)
    cli_ok(project.root, "jobs", "show", str(task_id))
    attempts = cli_ok(project.root, "attempts", "list")
    assert attempts["total"] == 1
    assert attempts["attempts"][0]["round_number"] == 1
    deleted = cli_ok(
        project.root,
        "attempts",
        "delete",
        "--strategy",
        "channel_breakout",
        "--yes",
    )
    assert deleted["deleted"] == 1
    assert cli_ok(project.root, "attempts", "list")["total"] == 0
    cli_ok(project.root, "jobs", "resume", str(task_id))
    answer = cli_ok(project.root, "worker")
    assert answer["tasks"][0]["state"] == "done"
    remaining = cli_ok(project.root, "attempts", "list")
    assert remaining["total"] == 1
    assert remaining["attempts"][0]["round_number"] == 2
    assert list_rounds(project.data_path, task_id)[0].state == "done"
