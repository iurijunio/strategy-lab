from datetime import datetime
import shutil

from api_families_project import (
    Quiet,
    change_state,
    claim_join,
    feb_candle,
    hand_month,
    make_family_project,
    make_task_project,
    mark_join_failed,
    mark_join_ready,
    project_root,
    update_task,
)
from api_families_reference import (
    ready_timeframes,
    reference_families,
    reference_family_lines,
)
from api_families_support import (
    FAMILIES_PAGE,
    FAMILY_LINES_PAGE,
    assert_families_response,
    assert_lines_response,
    assert_redo_response,
    client_for_project,
)
from api_families_project import build_family_document, write_family_file

JSON_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}


def _get(client, path, params=None):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_redo_protection_and_queued_task_refusal(tmp_path, monkeypatch):
    project = make_family_project(
        tmp_path,
        monkeypatch,
        states={},
        finish_task=False,
        name="queued",
    )
    url = FAMILIES_PAGE.format(project.task_id)
    with client_for_project(project.root) as client:
        missing_header = client.post(url, json={})
        assert missing_header.status_code == 403
        assert missing_header.json()["code"] == "origin_refused"
        missing_type = client.post(
            url,
            content="{}",
            headers={"X-Slab-Client": "1"},
        )
        assert missing_type.status_code == 400
        assert missing_type.json()["code"] == "usage_error"
        refused = client.post(url, json={}, headers=JSON_HEADERS)
        assert refused.status_code == 409
        payload = refused.json()
        assert payload["code"] == "task_state_invalid"
        assert payload["state"] == "queued"
        missing = client.post(
            FAMILIES_PAGE.format(999),
            json={},
            headers=JSON_HEADERS,
        )
        assert missing.status_code == 404
        assert missing.json()["code"] == "task_not_found"


def test_redo_requires_finished_timeframe(tmp_path, monkeypatch):
    root, _, task, _, _, _ = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb_candle())],
        name="no-rounds",
    )
    assert change_state(root / "data", task.id, "queued", "running")
    assert change_state(root / "data", task.id, "running", "done")
    url = FAMILIES_PAGE.format(task.id)
    with client_for_project(root) as client:
        response = client.post(url, json={}, headers=JSON_HEADERS)
    assert response.status_code == 409
    payload = response.json()
    assert payload["code"] == "task_state_invalid"
    assert "timeframe" in payload["message"]


def test_redo_accepted_hides_old_families_and_serves_new(tmp_path, monkeypatch):
    project = make_family_project(tmp_path, monkeypatch)
    task_id = project.task_id
    families_url = FAMILIES_PAGE.format(task_id)
    lines_url = f"/api/v1/searches/{task_id}/lines"
    with client_for_project(project.root) as client:
        old = _get(client, families_url, {"page_size": "200"})
        assert_families_response(old)
        old_ids = [item["id"] for item in old["families"]]
        accepted = client.post(families_url, json={}, headers=JSON_HEADERS)
        assert accepted.status_code == 200, accepted.text
        body = accepted.json()
        assert_redo_response(body)
        assert body["id"] == task_id
        assert [item["timeframe"] for item in body["families"]] == ["M1", "M5"]
        assert all(item["state"] == "queued" for item in body["families"])
        assert all(item["count"] is None for item in body["families"])
        assert body["worker"]["state"] == "starting"
        assert body["worker"]["started_at"] is None
        again = client.post(families_url, json={}, headers=JSON_HEADERS)
        assert again.status_code == 409
        assert again.json()["code"] == "task_state_invalid"
        assert again.json()["state"] == "join_queued"
        empty = _get(client, families_url, {"page_size": "200"})
        assert_families_response(empty)
        assert empty["families"] == []
        assert empty["total_families"] == 0
        lines = _get(client, lines_url, {"page_size": "200"})
        assert_lines_response(lines)
        assert all(item["family_id"] is None for item in lines["lines"])
        gone = client.get(FAMILY_LINES_PAGE.format(task_id, "M1-0"))
        assert gone.status_code == 404
        assert gone.json()["code"] == "family_not_found"
        assert (project.folder / "M1.families.json").is_file()
        assert claim_join(project.data_path, task_id, "M1") is not None
        assert claim_join(project.data_path, task_id, "M5") is not None
        assert mark_join_failed(
            project.data_path,
            task_id,
            "M5",
            "recompute_mismatch",
            "numbers differ",
        )
        ids = project.ids_by_tf["M1"]
        new_groups = [
            [ids[2]],
            [ids[0], ids[1]],
            [ids[3]],
            [ids[4]],
            [ids[5]],
            [ids[6]],
            [ids[7]],
        ]
        new_doc = build_family_document("M1", new_groups, project.lines_by_id)
        write_family_file(project.folder, "M1", new_doc)
        assert mark_join_ready(
            project.data_path,
            task_id,
            "M1",
            line_count=8,
            family_count=7,
            min_equal_trades=0.7,
        )
        project.docs["M1"] = new_doc
        project.states = {"M1": "ready", "M5": "failed"}
        ready = ready_timeframes(project)
        fresh = _get(client, families_url, {"page_size": "200"})
        assert_families_response(fresh)
        expected, total, _ = reference_families(project, ready, page=1, page_size=200)
        assert fresh["families"] == expected
        assert fresh["total_families"] == total
        first = next(item for item in fresh["families"] if item["id"] == "M1-0")
        assert first["cover_line"]["id"] == ids[2]
        old_first = next(item for item in old["families"] if item["id"] == "M1-0")
        assert old_first["cover_line"]["id"] == ids[0]
        family_lines = _get(
            client,
            FAMILY_LINES_PAGE.format(task_id, "M1-0"),
            {"page_size": "200"},
        )
        expected_lines, _, _ = reference_family_lines(
            project, ready, "M1-0", page=1, page_size=200
        )
        assert family_lines["lines"] == expected_lines
        assert old_ids != [item["id"] for item in fresh["families"]]


def _months_after_cut(data_path, instrument, task_id):
    from strategy_lab.storage.queue.tasks import get_task

    task = get_task(data_path, task_id)
    cut = datetime.fromisoformat(task.holdout_cut).date()
    changed = []
    for path in sorted((data_path / "candles" / instrument).glob("*/v*.parquet")):
        first_day = datetime.fromisoformat(path.parent.name + "-01").date()
        if first_day >= cut:
            changed.append(path)
    return changed


def test_redo_after_cut_keeps_same_families(tmp_path, monkeypatch):
    from line_support import Quiet as LineQuiet
    from line_support import make_task_project_for_hand

    from strategy_lab.jobs.prepare.signature import code_signature
    from strategy_lab.jobs.worker.loop import run_worker
    from strategy_lab.storage.queue.family_joins import list_family_joins
    from strategy_lab.storage.queue.tasks import get_task

    root, data_path, task, folder, _, _ = make_task_project_for_hand(
        tmp_path, monkeypatch
    )
    for name in ("search.json", "device_auto.json"):
        shutil.copyfile(
            project_root() / "configs" / "defaults" / name,
            root / "configs" / "defaults" / name,
        )
    assert change_state(data_path, task.id, "queued", "running")
    assert change_state(data_path, task.id, "running", "done")
    families_url = FAMILIES_PAGE.format(task.id)
    lines_url = f"/api/v1/searches/{task.id}/lines"
    with client_for_project(root) as client:
        queued = client.post(families_url, json={}, headers=JSON_HEADERS)
        assert queued.status_code == 200, queued.text
        run_worker(root, stream=LineQuiet(), signature=code_signature())
        assert list_family_joins(data_path, task.id)[0].state == "ready"
        before_families = _get(client, families_url, {"page_size": "200"})
        assert_families_response(before_families)
        assert before_families["total_families"] >= 1
        before_lines = _get(client, lines_url, {"page_size": "200"})
        assert_lines_response(before_lines)
        before_family_lines = _get(
            client,
            FAMILY_LINES_PAGE.format(task.id, "M1-0"),
            {"page_size": "200"},
        )
        changed = _months_after_cut(data_path, "alpha", task.id)
        assert changed
        for path in changed:
            path.write_bytes(b"changed after the holdout cut")
        again = client.post(families_url, json={}, headers=JSON_HEADERS)
        assert again.status_code == 200, again.text
        run_worker(root, stream=LineQuiet(), signature=code_signature())
        assert list_family_joins(data_path, task.id)[0].state == "ready"
        after_families = _get(client, families_url, {"page_size": "200"})
        after_lines = _get(client, lines_url, {"page_size": "200"})
        after_family_lines = _get(
            client,
            FAMILY_LINES_PAGE.format(task.id, "M1-0"),
            {"page_size": "200"},
        )
        assert after_families == before_families
        assert after_lines == before_lines
        assert after_family_lines == before_family_lines
