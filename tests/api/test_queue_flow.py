from queue_support import (
    INSTRUMENT,
    JSON_HEADERS,
    STRATEGY_NAME,
    TWO_ROUNDS,
    api_server,
    client_for,
    make_api_project,
    make_project,
    make_task,
    read_events,
    stop_recorded_pids,
    tree_hashes,
    wait_until,
)

from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.family_joins import list_family_joins
from strategy_lab.storage.queue.tasks import create_task, get_task


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def test_criterion_1_queue_flow_through_http_api_only(tmp_path):
    project, base_url = make_api_project(tmp_path, name="flow", strategy=TWO_ROUNDS)
    log = tmp_path / "opens.jsonl"
    try:
        with file_lock(project.data_path / "import.lock"):
            with api_server(tmp_path, project, base_url, mode="real", opener_log=log):
                with client_for(base_url) as client:
                    created = client.post(
                        "/api/v1/searches",
                        json={
                            "strategy": STRATEGY_NAME,
                            "instrument": INSTRUMENT,
                            "run": True,
                        },
                        headers=JSON_HEADERS,
                    )
                    assert created.status_code == 200
                    created_payload = created.json()
                    task_id = created_payload["id"]
                    assert created_payload["state"] == "queued"
                    assert created_payload["worker"]["last_error"] is None

                    def state_is(expected):
                        return lambda: (
                            client.get(f"/api/v1/jobs/{task_id}").json().get("state")
                            == expected
                        )

                    wait_until(state_is("running"), timeout=90)
                    wait_until(
                        lambda: (
                            client.get("/api/v1/worker").json()["state"] == "running"
                        ),
                        timeout=90,
                    )
                    worker = client.get("/api/v1/worker").json()
                    assert worker["started_at"] is not None
                    assert worker["last_error"] is None

                    paused = client.post(
                        f"/api/v1/jobs/{task_id}/pause",
                        json={},
                        headers=JSON_HEADERS,
                    )
                    assert paused.status_code == 200
                    assert paused.json()["state"] == "running"
                    assert paused.json()["pending"] is True
                    assert paused.json()["pending_request"] == "pause"
                    wait_until(state_is("paused"), timeout=90)
                    wait_until(
                        lambda: (
                            client.get("/api/v1/worker").json()["state"] == "stopped"
                        ),
                        timeout=90,
                    )

                    resumed = client.post(
                        f"/api/v1/jobs/{task_id}/resume",
                        json={},
                        headers=JSON_HEADERS,
                    )
                    assert resumed.status_code == 200
                    resumed_payload = resumed.json()
                    assert resumed_payload["state"] == "queued"
                    assert resumed_payload["pending"] is False
                    assert resumed_payload["worker"]["last_error"] is None
                    wait_until(state_is("running"), timeout=90)

                    cancelled = client.post(
                        f"/api/v1/jobs/{task_id}/cancel",
                        json={},
                        headers=JSON_HEADERS,
                    )
                    assert cancelled.status_code == 200
                    assert cancelled.json()["state"] == "running"
                    assert cancelled.json()["pending_request"] == "cancel"
                    wait_until(state_is("cancelled"), timeout=90)
                    wait_until(
                        lambda: (
                            client.get("/api/v1/worker").json()["state"] == "stopped"
                        ),
                        timeout=90,
                    )

                    deleted = client.delete(
                        f"/api/v1/jobs/{task_id}", headers=JSON_HEADERS
                    )
                    assert deleted.status_code == 200
                    deleted_payload = deleted.json()
                    assert deleted_payload["deleted"] is True
                    assert deleted_payload["attempts_kept"] is True
                    missing = client.get(f"/api/v1/jobs/{task_id}")
                    assert missing.status_code == 404
                    assert missing.json()["code"] == "task_not_found"
                    listed = client.get("/api/v1/jobs")
                    assert listed.status_code == 200
                    assert listed.json() == {"tasks": []}
    finally:
        stop_recorded_pids(log)


def test_criterion_3_search_finishes_after_api_closed_matches_uninterrupted(tmp_path):
    api_project, base_url = make_api_project(
        tmp_path, name="api_closed", strategy=TWO_ROUNDS
    )
    log = tmp_path / "opens.jsonl"
    try:
        with file_lock(api_project.data_path / "import.lock"):
            with api_server(
                tmp_path, api_project, base_url, mode="real", opener_log=log
            ) as process:
                with client_for(base_url) as client:
                    created = client.post(
                        "/api/v1/searches",
                        json={
                            "strategy": STRATEGY_NAME,
                            "instrument": INSTRUMENT,
                            "run": True,
                        },
                        headers=JSON_HEADERS,
                    )
                    assert created.status_code == 200
                    task_id = created.json()["id"]
                    wait_until(
                        lambda: (
                            client.get(f"/api/v1/jobs/{task_id}").json().get("state")
                            == "running"
                        ),
                        timeout=90,
                    )
                    assert process.poll() is None
            assert process.returncode == 0
            assert get_task(api_project.data_path, task_id).state in {
                "running",
                "queued",
            }
        wait_until(
            lambda: get_task(api_project.data_path, task_id).state == "done",
            timeout=180,
        )
        wait_until(
            lambda: (
                [
                    join.state
                    for join in list_family_joins(api_project.data_path, task_id)
                ]
                == ["ready"]
            ),
            timeout=180,
        )
    finally:
        stop_recorded_pids(log)
    api_task = get_task(api_project.data_path, task_id)
    api_folder = api_project.data_path / api_task.result_folder
    api_files = tree_hashes(api_folder)
    assert api_files
    assert api_task.state == "done"

    clean_project = make_project(tmp_path, name="clean", strategy=TWO_ROUNDS)
    clean_task = make_task(clean_project)
    answer = run_worker(clean_project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    clean_saved = get_task(clean_project.data_path, clean_task.id)
    clean_folder = clean_project.data_path / clean_saved.result_folder
    assert tree_hashes(clean_folder) == api_files
    assert api_task.total_rounds == 2


def test_request_stored_before_api_opens_runs_when_api_opens(tmp_path):
    project, base_url = make_api_project(tmp_path, name="restart")
    task = create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        run_requested=True,
    )
    log = tmp_path / "opens.jsonl"
    try:
        with api_server(tmp_path, project, base_url, mode="real", opener_log=log):
            with client_for(base_url) as client:
                wait_until(
                    lambda: (
                        client.get(f"/api/v1/jobs/{task.id}").json().get("state")
                        == "done"
                    ),
                    timeout=180,
                )
            assert len(read_events(log)) == 1
    finally:
        stop_recorded_pids(log)
    assert get_task(project.data_path, task.id).state == "done"
