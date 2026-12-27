from queue_support import (
    JSON_HEADERS,
    api_server,
    client_for,
    make_api_project,
    read_events,
    snapshot,
)


def assert_worker_shape(worker):
    assert set(worker) == {"state", "started_at", "last_error"}
    assert type(worker["state"]) is str
    assert worker["state"] in {"stopped", "starting", "running"}
    assert worker["started_at"] is None or type(worker["started_at"]) is str
    error = worker["last_error"]
    if error is not None:
        assert set(error) == {"code", "message"}
        assert type(error["code"]) is str
        assert type(error["message"]) is str


def test_worker_routes_fresh_project_shape_and_no_files_created(tmp_path):
    project, base_url = make_api_project(tmp_path, name="fresh")
    log = tmp_path / "opens.jsonl"
    with api_server(tmp_path, project, base_url, mode="idle", opener_log=log):
        with client_for(base_url) as client:
            before = snapshot(project.root)
            response = client.get("/api/v1/worker")
            assert response.status_code == 200
            assert response.json() == {
                "state": "stopped",
                "started_at": None,
                "last_error": None,
            }
            assert_worker_shape(response.json())
            assert snapshot(project.root) == before
            started = client.post("/api/v1/worker", json={}, headers=JSON_HEADERS)
            assert started.status_code == 200
            assert started.json() == {
                "state": "stopped",
                "started_at": None,
                "last_error": None,
            }
            assert_worker_shape(started.json())
            assert snapshot(project.root) == before
    assert read_events(log) == []


def test_run_false_never_opens_and_post_worker_marks_queue(tmp_path):
    project, base_url = make_api_project(tmp_path, name="idle")
    log = tmp_path / "opens.jsonl"
    with api_server(tmp_path, project, base_url, mode="idle", opener_log=log):
        with client_for(base_url) as client:
            queued = client.post(
                "/api/v1/searches",
                json={
                    "strategy": "channel_breakout",
                    "instrument": "alpha",
                    "run": False,
                },
                headers=JSON_HEADERS,
            )
            assert queued.status_code == 200
            assert queued.json()["worker"]["state"] == "stopped"
            assert read_events(log) == []
            running = client.post(
                "/api/v1/searches",
                json={
                    "strategy": "channel_breakout",
                    "instrument": "alpha",
                    "run": True,
                },
                headers=JSON_HEADERS,
            )
            assert running.status_code == 200
            worker = running.json()["worker"]
            assert_worker_shape(worker)
            assert worker["state"] == "starting"
            assert worker["started_at"] is None
            assert worker["last_error"] is None
            assert len(read_events(log)) == 1
            current = client.get("/api/v1/worker")
            assert current.status_code == 200
            assert current.json()["state"] == "starting"
            retried = client.post("/api/v1/worker", json={}, headers=JSON_HEADERS)
            assert retried.status_code == 200
            assert retried.json()["state"] == "starting"
            assert len(read_events(log)) == 1
            tasks = client.get("/api/v1/jobs").json()["tasks"]
            assert [task["run_requested"] for task in tasks] == [True, True]


def test_failing_opener_returns_200_and_keeps_requests_queued(tmp_path):
    project, base_url = make_api_project(tmp_path, name="failing")
    log = tmp_path / "opens.jsonl"
    with api_server(tmp_path, project, base_url, mode="failing", opener_log=log):
        with client_for(base_url) as client:
            created = client.post(
                "/api/v1/searches",
                json={
                    "strategy": "channel_breakout",
                    "instrument": "alpha",
                    "run": True,
                },
                headers=JSON_HEADERS,
            )
            assert created.status_code == 200
            payload = created.json()
            assert payload["state"] == "queued"
            worker = payload["worker"]
            assert_worker_shape(worker)
            assert worker["state"] == "stopped"
            assert worker["started_at"] is None
            assert worker["last_error"]["code"] == "worker_start_failed"
            assert "test failure" in worker["last_error"]["message"]
            task_id = payload["id"]
            item = client.get(f"/api/v1/jobs/{task_id}").json()
            assert item["state"] == "queued"
            assert item["run_requested"] is True
            queued = client.post(
                "/api/v1/searches",
                json={
                    "strategy": "channel_breakout",
                    "instrument": "alpha",
                    "run": False,
                },
                headers=JSON_HEADERS,
            )
            queued_id = queued.json()["id"]
            paused = client.post(
                f"/api/v1/jobs/{queued_id}/pause",
                json={},
                headers=JSON_HEADERS,
            )
            assert paused.status_code == 200
            assert paused.json()["state"] == "paused"
            resumed = client.post(
                f"/api/v1/jobs/{queued_id}/resume",
                json={},
                headers=JSON_HEADERS,
            )
            assert resumed.status_code == 200
            resumed_payload = resumed.json()
            assert resumed_payload["state"] == "queued"
            assert resumed_payload["pending"] is False
            assert resumed_payload["pending_request"] is None
            resume_worker = resumed_payload["worker"]
            assert_worker_shape(resume_worker)
            assert resume_worker["state"] == "stopped"
            assert resume_worker["last_error"]["code"] == "worker_start_failed"
            item = client.get(f"/api/v1/jobs/{queued_id}").json()
            assert item["state"] == "queued"
            assert item["run_requested"] is True
            retried = client.post("/api/v1/worker", json={}, headers=JSON_HEADERS)
            assert retried.status_code == 200
            retry_worker = retried.json()
            assert_worker_shape(retry_worker)
            assert retry_worker["state"] == "stopped"
            assert retry_worker["last_error"]["code"] == "worker_start_failed"
            item = client.get(f"/api/v1/jobs/{queued_id}").json()
            assert item["state"] == "queued"
            assert item["run_requested"] is True
    assert len(read_events(log)) >= 3


def test_resume_checks_queue_at_once_with_long_watcher_interval(tmp_path):
    project, base_url = make_api_project(tmp_path, name="long_resume")
    log = tmp_path / "opens.jsonl"
    with api_server(
        tmp_path, project, base_url, mode="idle", opener_log=log, interval=60.0
    ):
        with client_for(base_url) as client:
            created = client.post(
                "/api/v1/searches",
                json={
                    "strategy": "channel_breakout",
                    "instrument": "alpha",
                    "run": False,
                },
                headers=JSON_HEADERS,
            )
            assert created.status_code == 200
            task_id = created.json()["id"]
            paused = client.post(
                f"/api/v1/jobs/{task_id}/pause",
                json={},
                headers=JSON_HEADERS,
            )
            assert paused.status_code == 200
            assert read_events(log) == []
            resumed = client.post(
                f"/api/v1/jobs/{task_id}/resume",
                json={},
                headers=JSON_HEADERS,
            )
            assert resumed.status_code == 200
            payload = resumed.json()
            assert payload["state"] == "queued"
            assert payload["worker"]["state"] == "starting"
            assert payload["worker"]["last_error"] is None
            assert len(read_events(log)) == 1


def test_post_worker_marks_all_queued_tasks_and_checks_at_once(tmp_path):
    project, base_url = make_api_project(tmp_path, name="long_post_worker")
    log = tmp_path / "opens.jsonl"
    with api_server(
        tmp_path, project, base_url, mode="idle", opener_log=log, interval=60.0
    ):
        with client_for(base_url) as client:
            ids = []
            for _ in range(2):
                created = client.post(
                    "/api/v1/searches",
                    json={
                        "strategy": "channel_breakout",
                        "instrument": "alpha",
                        "run": False,
                    },
                    headers=JSON_HEADERS,
                )
                assert created.status_code == 200
                ids.append(created.json()["id"])
            listed = client.get("/api/v1/jobs").json()["tasks"]
            assert all(item["run_requested"] is False for item in listed)
            assert read_events(log) == []
            posted = client.post("/api/v1/worker", json={}, headers=JSON_HEADERS)
            assert posted.status_code == 200
            payload = posted.json()
            assert payload["state"] == "starting"
            assert payload["last_error"] is None
            assert len(read_events(log)) == 1
            listed = client.get("/api/v1/jobs").json()["tasks"]
            by_id = {item["id"]: item for item in listed}
            assert set(by_id) == set(ids)
            assert all(item["run_requested"] is True for item in listed)
