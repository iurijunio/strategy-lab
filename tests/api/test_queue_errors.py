from queue_support import (
    INSTRUMENT,
    JSON_HEADERS,
    STRATEGY_NAME,
    api_server,
    client_for,
    make_api_project,
    snapshot,
)
from manage_support import subprocess_lock

from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    update_task,
)


def assert_error(response, status, code):
    assert response.status_code == status
    payload = response.json()
    assert type(payload["code"]) is str and payload["code"] == code
    assert type(payload["message"]) is str and payload["message"]
    assert type(payload["hint"]) is str and payload["hint"]
    return payload


def make_done(project):
    task = create_task(
        project.data_path, "search", STRATEGY_NAME, INSTRUMENT, total_rounds=1
    )
    assert change_state(project.data_path, task.id, "queued", "running")
    assert change_state(project.data_path, task.id, "running", "done")
    return task


def test_protection_on_new_routes_refuses_and_changes_nothing(tmp_path):
    project, base_url = make_api_project(tmp_path, name="protect")
    with api_server(tmp_path, project, base_url, mode="idle"):
        with client_for(base_url) as client:
            before = snapshot(project.root)
            changing = [
                ("post", "/api/v1/worker", True),
                ("post", "/api/v1/jobs/999/pause", True),
                ("post", "/api/v1/jobs/999/resume", True),
                ("post", "/api/v1/jobs/999/cancel", True),
                ("delete", "/api/v1/jobs/999", False),
            ]
            for method, path, has_json in changing:
                call = getattr(client, method)
                headers = {"Content-Type": "application/json"} if has_json else {}
                body_kwargs = {"json": {}} if has_json else {}
                response = call(path, headers=headers, **body_kwargs)
                assert_error(response, 403, "origin_refused")
                bad_client = dict(headers)
                bad_client["X-Slab-Client"] = "0"
                response = call(path, headers=bad_client, **body_kwargs)
                assert_error(response, 403, "origin_refused")
                evil = {
                    **headers,
                    "X-Slab-Client": "1",
                    "Origin": "http://evil.example",
                }
                response = call(path, headers=evil, **body_kwargs)
                assert_error(response, 403, "origin_refused")
                evil_host = {**headers, "X-Slab-Client": "1", "Host": "evil.example"}
                response = call(path, headers=evil_host, **body_kwargs)
                assert_error(response, 403, "origin_refused")
                if has_json:
                    plain = {"Content-Type": "text/plain", "X-Slab-Client": "1"}
                    response = call(path, content="{}", headers=plain)
                    assert_error(response, 400, "usage_error")
            for path in ("/api/v1/worker", "/api/v1/jobs", "/api/v1/jobs/999"):
                response = client.get(path, headers={"Origin": "http://evil.example"})
                assert_error(response, 403, "origin_refused")
                response = client.get(path, headers={"Host": "evil.example"})
                assert_error(response, 403, "origin_refused")
            allowed = client.get(
                "/api/v1/worker", headers={"Origin": "http://localhost:5173"}
            )
            assert allowed.status_code == 200
            assert (
                allowed.headers["access-control-allow-origin"]
                == "http://localhost:5173"
            )
            assert snapshot(project.root) == before


def test_error_statuses_and_codes_on_queue_routes(tmp_path):
    project, base_url = make_api_project(tmp_path, name="errors")
    done = make_done(project)
    running = create_task(
        project.data_path, "search", STRATEGY_NAME, INSTRUMENT, total_rounds=1
    )
    assert change_state(project.data_path, running.id, "queued", "running")
    holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:
        with api_server(tmp_path, project, base_url, mode="idle"):
            with client_for(base_url) as client:
                missing_get = client.get("/api/v1/jobs/999")
                assert_error(missing_get, 404, "task_not_found")
                bad_path = client.get("/api/v1/jobs/abc")
                assert_error(bad_path, 400, "usage_error")
                for action in ("pause", "resume", "cancel"):
                    response = client.post(
                        f"/api/v1/jobs/999/{action}",
                        json={},
                        headers=JSON_HEADERS,
                    )
                    assert_error(response, 404, "task_not_found")
                assert_error(
                    client.delete("/api/v1/jobs/999", headers=JSON_HEADERS),
                    404,
                    "task_not_found",
                )
                for action in ("pause", "resume", "cancel"):
                    response = client.post(
                        f"/api/v1/jobs/{done.id}/{action}",
                        json={},
                        headers=JSON_HEADERS,
                    )
                    payload = assert_error(response, 409, "task_state_invalid")
                    if action != "resume":
                        assert payload["state"] == "done"
                refused = client.delete(
                    f"/api/v1/jobs/{running.id}", headers=JSON_HEADERS
                )
                payload = assert_error(refused, 409, "task_state_invalid")
                assert payload["state"] == "running"
                method = client.put("/api/v1/jobs", headers={"X-Slab-Client": "1"})
                assert_error(method, 405, "method_not_allowed")
    finally:
        holder.terminate()
        holder.wait(timeout=10)


def test_damaged_task_error_carries_task_id_and_delete_works(tmp_path):
    project, base_url = make_api_project(tmp_path, name="damaged")
    task = create_task(
        project.data_path, "search", STRATEGY_NAME, INSTRUMENT, total_rounds=1
    )
    relative = f"searches/alpha/channel_breakout/{task.id:04d}_2025-01-02"
    update_task(project.data_path, task.id, result_folder=relative)
    folder = project.data_path / relative
    folder.mkdir(parents=True)
    (folder / "data.txt").write_text("stored", encoding="utf-8")
    with open_database(project.data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                "UPDATE tasks SET request_json = ?, click_configuration_json = ? "
                "WHERE id = ?",
                ("{broken", "{broken", task.id),
            )
    with api_server(tmp_path, project, base_url, mode="idle"):
        with client_for(base_url) as client:
            listed = client.get("/api/v1/jobs")
            payload = assert_error(listed, 500, "schema_invalid")
            assert payload["task_id"] == task.id
            deleted = client.delete(f"/api/v1/jobs/{task.id}", headers=JSON_HEADERS)
            assert deleted.status_code == 200
            assert deleted.json() == {
                "id": task.id,
                "deleted": True,
                "folder_removed": True,
                "attempts_kept": True,
            }
            assert not folder.exists()
            empty = client.get("/api/v1/jobs")
            assert empty.status_code == 200
            assert empty.json() == {"tasks": []}
