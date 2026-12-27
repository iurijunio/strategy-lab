import json

import pytest

from job_support import (
    INSTRUMENT,
    STRATEGY_NAME,
    make_project,
)
from manage_support import error_code, sample_summary, subprocess_lock

from strategy_lab.cli.main import main
from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.remove import delete_job
from strategy_lab.jobs.state.worker_lock import recover_before_command
from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.attempts import list_attempts
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    get_task,
    list_tasks,
    request_task_action,
    update_task,
)

ROUND_KEY = "M1:long:points:stop_multiple:no_signal_exit"


def corrupt_task_json(data_path, task_id):
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                "UPDATE tasks SET configuration_json = ?, request_json = ?, "
                "click_configuration_json = ? WHERE id = ?",
                ("{broken", "{broken", "{broken", task_id),
            )


def task_state(data_path, task_id):
    with open_database(data_path) as connection:
        row = connection.execute(
            "SELECT state, failure_code FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
    return None if row is None else (row[0], row[1])


def make_done_with_attempt(project, task):
    assert change_state(project.data_path, task.id, "queued", "running")
    start_round(project.data_path, task.id, 1, ROUND_KEY)
    record_round_result(
        project.data_path,
        task.id,
        1,
        sample_summary(ROUND_KEY),
        attempt_date="2025-01-02",
    )
    assert change_state(project.data_path, task.id, "running", "done")


def make_folder(project, task_id):
    relative = f"searches/alpha/channel_breakout/{task_id:04d}_2025-01-02"
    folder = project.data_path / relative
    folder.mkdir(parents=True)
    (folder / "marker.txt").write_text("keep", encoding="utf-8")
    update_task(project.data_path, task_id, result_folder=relative)
    return relative, folder


def test_schema_invalid_error_carries_task_id_in_details(tmp_path):
    project = make_project(tmp_path)
    task = create_task(project.data_path, "search", STRATEGY_NAME, INSTRUMENT)
    corrupt_task_json(project.data_path, task.id)
    for action in (
        lambda: get_task(project.data_path, task.id),
        lambda: list_tasks(project.data_path),
    ):
        with pytest.raises(SlabError) as info:
            action()
        assert info.value.code == "schema_invalid"
        assert info.value.details == {"task_id": task.id}
        assert info.value.to_dict()["task_id"] == task.id


@pytest.mark.parametrize("state", ["queued", "failed", "done"])
def test_delete_damaged_task_removes_recorded_folder_and_keeps_attempts(
    tmp_path, state
):
    project = make_project(tmp_path, name=f"project_{state}")
    task = create_task(project.data_path, "search", STRATEGY_NAME, INSTRUMENT)
    other = create_task(project.data_path, "search", STRATEGY_NAME, INSTRUMENT)
    if state == "failed":
        assert change_state(project.data_path, task.id, "queued", "running")
        assert change_state(project.data_path, task.id, "running", "failed")
    elif state == "done":
        make_done_with_attempt(project, task)
    relative, folder = make_folder(project, task.id)
    other_relative, other_folder = make_folder(project, other.id)
    corrupt_task_json(project.data_path, task.id)
    result = delete_job(project.root, task.id)
    assert result == {
        "status": "ok",
        "id": task.id,
        "deleted": True,
        "folder_removed": True,
        "attempts_kept": True,
    }
    assert task_state(project.data_path, task.id) is None
    assert not folder.exists()
    assert other_folder.exists()
    assert get_task(project.data_path, other.id) is not None
    attempts = list_attempts(project.data_path)
    if state == "done":
        assert len(attempts) == 1
        assert attempts[0].task_id == task.id
    else:
        assert attempts == []
    assert (project.data_path / relative).exists() is False
    assert (project.data_path / other_relative).exists() is True


def test_cli_delete_works_for_damaged_queued_task(tmp_path, capsys):
    project = make_project(tmp_path)
    task = create_task(project.data_path, "search", STRATEGY_NAME, INSTRUMENT)
    corrupt_task_json(project.data_path, task.id)
    code = main(["jobs", "delete", str(task.id)], root=project.root)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    payload = json.loads(captured.out)
    assert payload["deleted"] is True
    assert payload["attempts_kept"] is True
    assert task_state(project.data_path, task.id) is None


def test_delete_damaged_running_task_refused_while_worker_live(tmp_path):
    project = make_project(tmp_path)
    task = create_task(project.data_path, "search", STRATEGY_NAME, INSTRUMENT)
    assert change_state(project.data_path, task.id, "queued", "running")
    corrupt_task_json(project.data_path, task.id)
    holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:
        error = error_code(delete_job, project.root, task.id)
    finally:
        holder.terminate()
        holder.wait(timeout=10)
    assert error.code == "task_state_invalid"
    assert error.details["state"] == "running"
    assert task_state(project.data_path, task.id) == ("running", None)


def test_recover_running_damaged_task_without_reading_json(tmp_path):
    project = make_project(tmp_path)
    crashed = create_task(project.data_path, "search", STRATEGY_NAME, INSTRUMENT)
    assert change_state(project.data_path, crashed.id, "queued", "running")
    corrupt_task_json(project.data_path, crashed.id)
    recovered, live = recover_before_command(project.data_path)
    assert (recovered, live) == ([crashed.id], False)
    assert task_state(project.data_path, crashed.id) == ("failed", "worker_crashed")
    cancelled = create_task(project.data_path, "search", STRATEGY_NAME, INSTRUMENT)
    assert change_state(project.data_path, cancelled.id, "queued", "running")
    assert request_task_action(project.data_path, cancelled.id, "cancel")
    corrupt_task_json(project.data_path, cancelled.id)
    recovered, live = recover_before_command(project.data_path)
    assert (recovered, live) == ([cancelled.id], False)
    assert task_state(project.data_path, cancelled.id) == ("cancelled", None)
