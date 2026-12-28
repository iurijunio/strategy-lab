import pytest

from job_support import INSTRUMENT, STRATEGY_NAME, make_project
from manage_support import sample_summary

from strategy_lab.jobs.manage import view as view_module
from strategy_lab.jobs.manage.view import list_jobs, show_job
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import change_state, create_task


CLI_LIST_ITEM_FIELDS = {
    "id",
    "type",
    "strategy",
    "instrument",
    "state",
    "pending_request",
    "created_at",
    "started_at",
    "finished_at",
    "failure_code",
    "failure_message",
    "total_rounds",
    "result_folder",
    "rounds_done",
    "current_round",
    "current_tests",
    "find_count",
}


def test_api_list_loads_rounds_in_one_query_and_keeps_cli_shape(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    tasks = [
        create_task(
            project.data_path, "search", STRATEGY_NAME, INSTRUMENT, total_rounds=1
        )
        for _ in range(5)
    ]
    calls = []
    original = view_module.list_rounds_by_task
    original_list_rounds = view_module.list_rounds

    def counted(data_path):
        calls.append(1)
        return original(data_path)

    def forbidden(*args, **kwargs):
        raise AssertionError("list must not query rounds per task")

    monkeypatch.setattr(view_module, "list_rounds_by_task", counted)
    monkeypatch.setattr(view_module, "list_rounds", forbidden)
    payload = list_jobs(project.root, for_api=True)
    assert len(payload["tasks"]) == 5
    assert [item["id"] for item in payload["tasks"]] == [task.id for task in tasks]
    assert calls == [1]
    cli_payload = list_jobs(project.root)
    assert len(cli_payload["tasks"]) == 5
    assert calls == [1, 1]
    for item in cli_payload["tasks"]:
        assert set(item) == CLI_LIST_ITEM_FIELDS
    monkeypatch.setattr(view_module, "list_rounds", original_list_rounds)
    shown = show_job(project.root, tasks[0].id)
    assert set(shown) == CLI_LIST_ITEM_FIELDS | {"status", "rounds"}
    assert shown["status"] == "ok"


def test_api_elapsed_seconds_sums_two_finished_rounds(tmp_path):
    project = make_project(tmp_path)
    task = create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        total_rounds=2,
    )
    assert change_state(project.data_path, task.id, "queued", "running")
    key = "M1:long:points:stop_multiple:no_signal_exit"
    for number, elapsed in ((1, 1.25), (2, 2.5)):
        start_round(project.data_path, task.id, number, key)
        summary = sample_summary(key)
        summary["elapsed_seconds"] = elapsed
        record_round_result(
            project.data_path,
            task.id,
            number,
            summary,
            attempt_date="2025-01-02",
        )
    assert change_state(project.data_path, task.id, "running", "done")
    item = list_jobs(project.root, for_api=True)["tasks"][0]
    assert item["state"] == "done"
    assert item["rounds_done"] == 2
    assert item["elapsed_seconds"] == pytest.approx(3.75)
    detail = show_job(project.root, task.id, for_api=True)
    assert len(detail["rounds"]) == 2
    assert [round_item["state"] for round_item in detail["rounds"]] == [
        "done",
        "done",
    ]
