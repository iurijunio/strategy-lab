import sqlite3

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.jobs.state.resume import resume_task
from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    get_task,
    list_tasks,
    mark_queued_run_requested,
    unmark_queued_run_requested,
)


def make_task(data_path, **kwargs):
    return create_task(data_path, "search", "alpha_strategy", "alpha", **kwargs)


def test_create_task_stores_request_click_configuration_and_false_by_default(tmp_path):
    request = {"strategy": "alpha_strategy", "instrument": "alpha", "changes": {}}
    click = {
        "strategy": {"exit_modes": ["no_signal_exit"]},
        "search": {"max_tests_per_round": 50},
        "instrument": {"price_scale": 1},
    }
    task = make_task(tmp_path, request=request, click_configuration=click)
    assert task.request == request
    assert task.click_configuration == click
    assert task.run_requested is False
    loaded = get_task(tmp_path, task.id)
    assert loaded.request == request
    assert loaded.click_configuration == click
    assert loaded.run_requested is False
    assert make_task(tmp_path, run_requested=True).run_requested is True


def test_mark_and_unmark_only_queued_tasks(tmp_path):
    states = ("queued", "running", "paused", "done", "failed", "cancelled")
    tasks = {}
    for state in states:
        task = make_task(tmp_path)
        if state != "queued":
            assert change_state(tmp_path, task.id, "queued", "running")
            if state != "running":
                target = "paused" if state == "paused" else state
                assert change_state(tmp_path, task.id, "running", target)
        tasks[state] = task
    assert mark_queued_run_requested(tmp_path) == 1
    for state, task in tasks.items():
        assert get_task(tmp_path, task.id).run_requested is (state == "queued")
    assert change_state(tmp_path, tasks["queued"].id, "queued", "running")
    assert unmark_queued_run_requested(tmp_path) == 0
    assert get_task(tmp_path, tasks["queued"].id).run_requested is True
    other = make_task(tmp_path, run_requested=True)
    assert unmark_queued_run_requested(tmp_path) == 1
    assert get_task(tmp_path, other.id).run_requested is False
    assert get_task(tmp_path, tasks["queued"].id).run_requested is True


def test_change_state_sets_run_requested_only_when_state_changes(tmp_path):
    task = make_task(tmp_path)
    assert (
        change_state(tmp_path, task.id, "paused", "queued", run_requested=True) is False
    )
    assert get_task(tmp_path, task.id).run_requested is False
    assert (
        change_state(tmp_path, task.id, "queued", "running", run_requested=True) is True
    )
    assert get_task(tmp_path, task.id).run_requested is True
    assert change_state(tmp_path, task.id, "running", "failed") is True
    assert get_task(tmp_path, task.id).run_requested is True
    assert (
        change_state(tmp_path, task.id, "failed", "queued", run_requested=False) is True
    )
    assert get_task(tmp_path, task.id).run_requested is False


@pytest.mark.parametrize(
    "column",
    ("configuration_json", "request_json", "click_configuration_json"),
)
def test_malformed_task_json_is_schema_invalid_and_names_task_and_column(
    tmp_path, column
):
    task = make_task(tmp_path)
    with open_database(tmp_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                f"UPDATE tasks SET {column} = ? WHERE id = ?",
                ("{broken", task.id),
            )
    for action in (lambda: get_task(tmp_path, task.id), lambda: list_tasks(tmp_path)):
        with pytest.raises(SlabError) as info:
            action()
        assert info.value.code == "schema_invalid"
        assert str(task.id) in info.value.message
        assert column in info.value.message
        assert info.value.hint


def test_run_requested_rejects_values_outside_zero_and_one(tmp_path):
    task = make_task(tmp_path)
    with open_database(tmp_path) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE tasks SET run_requested = 2 WHERE id = ?", (task.id,)
            )
        row = connection.execute(
            "SELECT run_requested FROM tasks WHERE id = ?", (task.id,)
        ).fetchone()
    assert row == (0,)


def test_resume_task_sets_run_requested_in_same_transaction(tmp_path):
    task = make_task(tmp_path)
    assert change_state(tmp_path, task.id, "queued", "running")
    assert change_state(tmp_path, task.id, "running", "failed")
    resumed = resume_task(tmp_path, task.id, "sig", run_requested=True)
    assert resumed.state == "queued"
    assert resumed.run_requested is True
    assert change_state(tmp_path, task.id, "queued", "running")
    assert change_state(tmp_path, task.id, "running", "paused")
    resumed = resume_task(tmp_path, task.id, "sig")
    assert resumed.state == "queued"
    assert resumed.run_requested is False
    with pytest.raises(SlabError) as info:
        resume_task(tmp_path, task.id, "sig", run_requested=True)
    assert info.value.code == "task_state_invalid"
    assert get_task(tmp_path, task.id).run_requested is False
