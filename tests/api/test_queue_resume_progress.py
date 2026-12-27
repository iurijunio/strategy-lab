from queue_support import (
    INSTRUMENT,
    JSON_HEADERS,
    STRATEGY_NAME,
    api_server,
    client_for,
    make_api_project,
    read_events,
    stop_recorded_pids,
)

from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    get_task,
)


def run_resume_case(tmp_path, mode):
    project, base_url = make_api_project(tmp_path, name=mode)
    task = create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        run_requested=True,
    )
    log = tmp_path / f"{mode}.jsonl"
    try:
        with api_server(
            tmp_path,
            project,
            base_url,
            mode=mode,
            opener_log=log,
            interval=60.0,
        ):
            assert len(read_events(log)) == 1
            assert change_state(project.data_path, task.id, "queued", "running")
            assert change_state(project.data_path, task.id, "running", "failed")
            with client_for(base_url) as client:
                resumed = client.post(
                    f"/api/v1/jobs/{task.id}/resume",
                    json={},
                    headers=JSON_HEADERS,
                )
                assert resumed.status_code == 200
                payload = resumed.json()
                assert payload["state"] == "queued"
                worker = payload["worker"]
                assert worker["state"] == "starting"
                assert worker["started_at"] is None
                assert worker["last_error"] is None
                assert len(read_events(log)) == 2
                item = client.get(f"/api/v1/jobs/{task.id}").json()
                assert item["state"] == "queued"
                assert item["run_requested"] is True
    finally:
        stop_recorded_pids(log)
    final = get_task(project.data_path, task.id)
    assert final.state == "queued"


def test_resume_clean_exit_after_failed_is_not_opening_failure(tmp_path):
    run_resume_case(tmp_path, "dead_first")


def test_resume_worker_exiting_after_resume_keeps_progress(tmp_path):
    run_resume_case(tmp_path, "exit_after_resume")
