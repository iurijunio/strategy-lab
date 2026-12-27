from job_support import (
    INSTRUMENT,
    STRATEGY_NAME,
    make_project,
    make_task,
)
from worker_support import (
    child_result,
    flight_paths,
    start_child,
    stop_child,
    wait_flight,
)

from strategy_lab.storage.queue.tasks import create_task, get_task


def add_requested(project):
    return create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        run_requested=True,
    )


def test_ctrl_c_unmarks_queued_requested_tasks(tmp_path):
    project = make_project(tmp_path)
    running = make_task(project)
    queued = add_requested(project)
    paths = flight_paths(project.root)
    process = start_child(
        tmp_path, "interrupt_unmark", project.root, "sig", interrupt=True, gate=True
    )
    try:
        wait_flight(process, paths["ready"])
        wait_flight(process, paths["joining"])
        paths["release"].write_text("go", encoding="utf-8")
        result = child_result(process, timeout=120)
    finally:
        stop_child(process)
    assert result["ok"] is False
    assert result["code"] == "worker_interrupted"
    assert get_task(project.data_path, running.id).state == "failed"
    assert get_task(project.data_path, running.id).failure_code == "worker_interrupted"
    final = get_task(project.data_path, queued.id)
    assert final.state == "queued"
    assert final.run_requested is False


def test_kill_does_not_unmark_queued_requested_tasks(tmp_path):
    project = make_project(tmp_path)
    running = make_task(project)
    queued = add_requested(project)
    paths = flight_paths(project.root)
    process = start_child(tmp_path, "kill_unmark", project.root, "sig", gate=True)
    try:
        wait_flight(process, paths["ready"])
        process.kill()
        process.wait(timeout=30)
    finally:
        stop_child(process)
    first = get_task(project.data_path, running.id)
    second = get_task(project.data_path, queued.id)
    assert first.state == "running"
    assert second.state == "queued"
    assert second.run_requested is True
