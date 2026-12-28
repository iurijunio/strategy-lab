import pytest

from queue_support import (
    INSTRUMENT,
    JSON_HEADERS,
    STRATEGY_NAME,
    api_server,
    client_for,
    make_api_project,
)
from queue_schema_support import (
    ACTION_FIELDS,
    DELETE_FIELDS,
    RESUME_FIELDS,
    assert_job_detail,
    assert_job_item,
    assert_types,
    assert_worker,
    setup_tasks,
)
from manage_support import subprocess_lock


def test_all_queue_endpoints_fields_and_types(tmp_path):
    project, base_url = make_api_project(tmp_path, name="schema")
    tasks = setup_tasks(project)
    holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:
        with api_server(tmp_path, project, base_url, mode="idle"):
            with client_for(base_url) as client:
                worker = client.get("/api/v1/worker")
                assert worker.status_code == 200
                assert_worker(worker.json())
                posted_worker = client.post(
                    "/api/v1/worker", json={}, headers=JSON_HEADERS
                )
                assert posted_worker.status_code == 200
                assert_worker(posted_worker.json())
                listed = client.get("/api/v1/jobs")
                assert listed.status_code == 200
                payload = listed.json()
                assert set(payload) == {"tasks"}
                assert type(payload["tasks"]) is list
                assert len(payload["tasks"]) == 5
                for item in payload["tasks"]:
                    assert_job_item(item)
                running_item = next(
                    item
                    for item in payload["tasks"]
                    if item["id"] == tasks["running"].id
                )
                assert running_item["state"] == "running"
                assert running_item["timeframes"] == ["M5", "M1"]
                assert running_item["max_tests_per_round"] == 123
                assert running_item["current_round"] == 1
                assert running_item["current_tests"] == 12
                assert running_item["find_count"] == 3
                assert running_item["rounds_done"] == 0
                assert running_item["elapsed_seconds"] > 0
                done_item = next(
                    item for item in payload["tasks"] if item["id"] == tasks["done"].id
                )
                assert done_item["state"] == "done"
                assert done_item["timeframes"] == ["M1"]
                assert done_item["max_tests_per_round"] == 77
                assert done_item["rounds_done"] == 1
                assert done_item["current_round"] is None
                assert done_item["current_tests"] is None
                assert done_item["find_count"] is None
                assert done_item["elapsed_seconds"] == pytest.approx(1.5)

                detail = client.get(f"/api/v1/jobs/{tasks['running'].id}")
                assert detail.status_code == 200
                detail_payload = detail.json()
                assert_job_detail(detail_payload)
                assert detail_payload["request"] == {
                    "strategy": STRATEGY_NAME,
                    "instrument": INSTRUMENT,
                    "changes": {"instruments/alpha": {"timeframes": ["M5", "M1"]}},
                }
                assert [item["timeframe"] for item in detail_payload["families"]] == [
                    "M5",
                    "M1",
                ]
                assert all(
                    item["state"] == "missing"
                    and item["count"] is None
                    and item["min_equal_trades"] is None
                    and item["failure_code"] is None
                    and item["failure_message"] is None
                    for item in detail_payload["families"]
                )
                assert len(detail_payload["rounds"]) == 1
                round_item = detail_payload["rounds"][0]
                assert round_item["state"] == "running"
                assert round_item["tests"] == 12
                assert round_item["find_count"] == 3

                old_detail = client.get(f"/api/v1/jobs/{tasks['done'].id}")
                assert old_detail.status_code == 200
                old_payload = old_detail.json()
                assert_job_detail(old_payload)
                assert old_payload["request"] is None
                assert old_payload["timeframes"] == ["M1"]
                assert old_payload["rounds"][0]["state"] == "done"
                assert old_payload["rounds"][0]["summary"] is not None
                assert old_payload["families"][0]["timeframe"] == "M1"

                paused = client.post(
                    f"/api/v1/jobs/{tasks['to_pause'].id}/pause",
                    json={},
                    headers=JSON_HEADERS,
                )
                assert paused.status_code == 200
                assert_types(paused.json(), ACTION_FIELDS)
                assert paused.json()["state"] == "paused"
                cancelled = client.post(
                    f"/api/v1/jobs/{tasks['to_pause'].id}/cancel",
                    json={},
                    headers=JSON_HEADERS,
                )
                assert cancelled.status_code == 200
                assert_types(cancelled.json(), ACTION_FIELDS)
                assert cancelled.json()["state"] == "cancelled"

                prep = client.post(
                    f"/api/v1/jobs/{tasks['to_resume'].id}/pause",
                    json={},
                    headers=JSON_HEADERS,
                )
                assert prep.status_code == 200
                resumed = client.post(
                    f"/api/v1/jobs/{tasks['to_resume'].id}/resume",
                    json={},
                    headers=JSON_HEADERS,
                )
                assert resumed.status_code == 200
                assert_types(resumed.json(), RESUME_FIELDS)
                assert_worker(resumed.json()["worker"])
                assert resumed.json()["state"] == "queued"

                deleted = client.delete(
                    f"/api/v1/jobs/{tasks['to_delete'].id}", headers=JSON_HEADERS
                )
                assert deleted.status_code == 200
                assert_types(deleted.json(), DELETE_FIELDS)
                assert deleted.json() == {
                    "id": tasks["to_delete"].id,
                    "deleted": True,
                    "folder_removed": True,
                    "attempts_kept": True,
                }
                assert not tasks["folder"].exists()
    finally:
        holder.terminate()
        holder.wait(timeout=10)
