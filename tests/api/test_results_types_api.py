from api_results_support import assert_lines_response, client_for_project
from line_support import (
    feb_candle,
    hand_month,
    line_settings_for,
    make_task_project,
    start_done_round,
    stored_row,
    write_line_round,
)

from strategy_lab.storage.queue.tasks import update_task


def _hand_project(tmp_path, monkeypatch, *, search_data=None, sheet_data=None):
    root, data_path, task, folder, round_item, job = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb_candle())],
        search_data=search_data,
        sheet_data=sheet_data,
    )
    start_done_round(data_path, task, round_item)
    write_line_round(
        folder,
        round_item,
        (1,),
        [stored_row()],
        line_settings_for(job),
    )
    return root, data_path, task


def test_lines_preserve_json_number_types_of_stop_and_target(tmp_path, monkeypatch):
    root, _, task = _hand_project(
        tmp_path,
        monkeypatch,
        search_data={"target_multiple": {"from": 0.15625, "to": 0.15625, "step": 1.0}},
        sheet_data={"stop_points": {"default": {"from": 305, "to": 305, "step": 1}}},
    )
    with client_for_project(root) as client:
        response = client.get(f"/api/v1/searches/{task.id}/lines")
    assert response.status_code == 200
    payload = response.json()
    assert_lines_response(payload)
    line = payload["lines"][0]
    assert line["stop"] == 305
    assert type(line["stop"]) is int
    assert line["target"] == 0.15625
    assert type(line["target"]) is float


def test_lines_preserve_percent_stop_float_type(tmp_path, monkeypatch):
    root, _, task = _hand_project(
        tmp_path,
        monkeypatch,
        search_data={
            "stop_types": ["percent"],
            "stop_percent": {"from": 0.15625, "to": 0.15625, "step": 1.0},
            "target_multiple": {"from": 2.0, "to": 2.0, "step": 1.0},
        },
    )
    with client_for_project(root) as client:
        response = client.get(f"/api/v1/searches/{task.id}/lines")
    assert response.status_code == 200
    payload = response.json()
    assert_lines_response(payload)
    line = payload["lines"][0]
    assert line["stop_type"] == "percent"
    assert line["stop"] == 0.15625
    assert type(line["stop"]) is float
    assert line["target"] == 2.0
    assert type(line["target"]) is float


def test_lines_answer_allows_null_rounds_total(tmp_path, monkeypatch):
    root, data_path, task = _hand_project(tmp_path, monkeypatch)
    update_task(data_path, task.id, total_rounds=None)
    with client_for_project(root) as client:
        response = client.get(f"/api/v1/searches/{task.id}/lines")
    assert response.status_code == 200
    payload = response.json()
    assert_lines_response(payload)
    assert payload["rounds_total"] is None
    assert payload["rounds_finished"] == 1
    assert payload["lines"]
