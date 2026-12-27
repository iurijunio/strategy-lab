import json

from search_support import (
    CHANGES,
    M5_ONLY,
    config_bytes,
    post_plan,
    post_search,
    snapshot,
)

from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.tasks import get_task, list_tasks

CREATED_FIELDS = {
    "id": int,
    "state": str,
    "total_rounds": int,
    "warnings": list,
    "worker": dict,
}
WORKER_FIELDS = {"state": str, "started_at": str | None, "last_error": dict | None}
WARNING_FIELDS = {"code": str, "message": str}


def test_create_fields_and_types(client, project):
    response = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "run": False},
    )
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == set(CREATED_FIELDS)
    assert type(payload["id"]) is int
    assert type(payload["state"]) is str
    assert type(payload["total_rounds"]) is int
    assert type(payload["warnings"]) is list
    assert type(payload["worker"]) is dict
    assert payload["state"] == "queued"
    assert payload["total_rounds"] == 182
    for item in payload["warnings"]:
        assert set(item) == set(WARNING_FIELDS)
        assert type(item["code"]) is str and type(item["message"]) is str
    worker = payload["worker"]
    assert set(worker) == set(WORKER_FIELDS)
    assert worker["state"] in {"stopped", "starting", "running"}
    assert type(worker["state"]) is str
    assert worker["started_at"] is None
    assert worker["last_error"] is None
    task = get_task(project / "data", payload["id"])
    assert task is not None
    assert task.state == "queued"
    assert task.total_rounds == payload["total_rounds"]


def test_run_true_is_default_and_false_only_queues(client, project):
    default = post_search(client, {"strategy": "channel_breakout", "instrument": "win"})
    false = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "run": False},
    )
    explicit = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "run": True},
    )
    assert [default.status_code, false.status_code, explicit.status_code] == [200] * 3
    tasks = {task.id: task for task in list_tasks(project / "data")}
    assert tasks[default.json()["id"]].run_requested is True
    assert tasks[false.json()["id"]].run_requested is False
    assert tasks[explicit.json()["id"]].run_requested is True


def test_plan_leaves_existing_tasks_unchanged(client, project):
    created = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "run": False},
    )
    task_id = created.json()["id"]
    before_task = get_task(project / "data", task_id)
    before_ids = [task.id for task in list_tasks(project / "data")]
    for _ in range(2):
        response = post_plan(
            client, {"strategy": "channel_breakout", "instrument": "win"}
        )
        assert response.status_code == 200
    assert [task.id for task in list_tasks(project / "data")] == before_ids
    assert get_task(project / "data", task_id) == before_task


def test_m5_only_create_uses_saved_click_configuration_and_keeps_files(client, project):
    before = config_bytes(project)
    response = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "changes": M5_ONLY},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rounds"] == 14
    assert payload["warnings"] == []
    task = get_task(project / "data", payload["id"])
    assert task.total_rounds == 14
    assert task.request == {
        "strategy": "channel_breakout",
        "instrument": "win",
        "changes": M5_ONLY,
    }
    assert task.click_configuration["instrument"]["timeframes"] == ["M5"]
    assert task.run_requested is True
    assert config_bytes(project) == before
    assert not (project / "configs" / "instruments" / "win.json").exists()
    assert not (project / "configs" / "search.json").exists()


def test_configuration_changed_after_request_keeps_stored_click_configuration(
    client, project
):
    response = post_search(
        client,
        {
            "strategy": "channel_breakout",
            "instrument": "win",
            "changes": M5_ONLY,
            "run": False,
        },
    )
    assert response.status_code == 200
    task_id = response.json()["id"]
    stored = get_task(project / "data", task_id).click_configuration
    (project / "configs" / "instruments").mkdir(parents=True, exist_ok=True)
    (project / "configs" / "instruments" / "win.json").write_text(
        json.dumps({"timeframes": ["M1"]}), encoding="utf-8"
    )
    (project / "configs" / "search.json").write_text(
        json.dumps({"directions": ["short"]}), encoding="utf-8"
    )
    task = get_task(project / "data", task_id)
    assert task.click_configuration == stored
    assert task.click_configuration["instrument"]["timeframes"] == ["M5"]
    assert task.click_configuration["search"]["directions"] == [
        "long",
        "short",
        "both",
    ]
    plan = post_plan(client, {"strategy": "channel_breakout", "instrument": "win"})
    assert plan.status_code == 200
    payload = plan.json()
    assert payload["total_rounds"] == 4
    assert [item["key"] for item in payload["rounds"]] == [
        "M1:short:points:stop_multiple:opposite_signal",
        "M1:short:points:stop_multiple:no_signal_exit",
        "M1:short:percent:stop_multiple:opposite_signal",
        "M1:short:percent:stop_multiple:no_signal_exit",
    ]


def test_create_reads_project_user_files(client, project):
    (project / "configs" / "instruments").mkdir(parents=True, exist_ok=True)
    (project / "configs" / "instruments" / "win.json").write_text(
        json.dumps({"timeframes": ["M5"]}), encoding="utf-8"
    )
    (project / "configs" / "search.json").write_text(
        json.dumps({"directions": ["long", "both"]}), encoding="utf-8"
    )
    response = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "run": False},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rounds"] == 10
    task = get_task(project / "data", payload["id"])
    assert task.total_rounds == 10
    assert task.click_configuration["instrument"]["timeframes"] == ["M5"]
    assert task.click_configuration["search"]["directions"] == ["long", "both"]


def test_create_returns_window_warning_when_time_is_off_step(client, project):
    response = post_search(
        client,
        {
            "strategy": "channel_breakout",
            "instrument": "win",
            "changes": {"instruments/win": {"last_entry_time": "17:50"}},
            "run": False,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    warnings = payload["warnings"]
    assert [item["code"] for item in warnings] == ["window_time_adjusted"]
    assert set(warnings[0]) == {"code", "message"}
    assert "17:50" in warnings[0]["message"]
    assert "17:30" in warnings[0]["message"]


def test_click_changes_and_saved_request_survive_later_configuration_change(
    client, project
):
    response = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "changes": CHANGES},
    )
    assert response.status_code == 200
    task = get_task(project / "data", response.json()["id"])
    assert task.request["changes"] == CHANGES
    assert task.click_configuration["search"]["directions"] == ["long", "both"]
    assert task.click_configuration["instrument"]["timeframes"] == ["M5"]


def test_create_reports_running_worker_from_lock_without_opening(client, project):
    data_path = project / "data"
    data_path.mkdir()
    with file_lock(data_path / "worker.lock"):
        response = post_search(
            client,
            {"strategy": "channel_breakout", "instrument": "win", "run": False},
        )
    assert response.status_code == 200
    assert response.json()["worker"] == {
        "state": "running",
        "started_at": None,
        "last_error": None,
    }
    stopped = post_search(
        client,
        {"strategy": "channel_breakout", "instrument": "win", "run": False},
    )
    assert stopped.json()["worker"] == {
        "state": "stopped",
        "started_at": None,
        "last_error": None,
    }


def test_create_protection_refuses_and_creates_nothing(client, project):
    before = snapshot(project)
    body = {"strategy": "channel_breakout", "instrument": "win"}
    refused = [
        ({"Content-Type": "application/json"}, 403, "origin_refused"),
        (
            {"Content-Type": "application/json", "X-Slab-Client": "0"},
            403,
            "origin_refused",
        ),
        (
            {
                "Content-Type": "application/json",
                "X-Slab-Client": "1",
                "Origin": "http://evil.example",
            },
            403,
            "origin_refused",
        ),
        (
            {
                "Content-Type": "application/json",
                "X-Slab-Client": "1",
                "Host": "evil.example",
            },
            403,
            "origin_refused",
        ),
        (
            {"Content-Type": "text/plain", "X-Slab-Client": "1"},
            400,
            "usage_error",
        ),
    ]
    for headers, status, code in refused:
        response = client.post(
            "/api/v1/searches",
            content=json.dumps(body),
            headers=headers,
        )
        assert response.status_code == status
        assert response.json()["code"] == code
    assert snapshot(project) == before
