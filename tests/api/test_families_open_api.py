from api_families_project import (
    SUMMARY,
    build_family_document,
    change_state,
    claim_join,
    feb_candle,
    hand_month,
    line_settings_for,
    make_task_project,
    mark_join_ready,
    read_round_lines,
    record_round_result,
    requeue_family_joins,
    start_round,
    stored_row,
    write_family_file,
    write_line_round,
)
from api_families_support import (
    FAMILIES_PAGE,
    FAMILY_LINES_PAGE,
    assert_families_response,
    assert_lines_response,
    client_for_project,
)


def _get(client, path, params=None):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_family_id_is_null_for_unmarked_line(tmp_path, monkeypatch):
    root, data_path, task, folder, round_item, job = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb_candle())],
        search_data={"seed_min_fr": 5.0},
        name="unmarked",
    )
    days = (1,)
    start_round(data_path, task.id, 1, round_item.key)
    record_round_result(
        data_path,
        task.id,
        1,
        {"round_key": round_item.key, **SUMMARY},
        attempt_date="2025-01-10",
    )
    write_line_round(
        folder,
        round_item,
        days,
        [stored_row(trades=3, net=1.0, drawdown=2.0, fr=0.5, weekday_trades=[3])],
        line_settings_for(job),
    )
    lines = read_round_lines(folder, 1, round_item.key)
    assert len(lines) == 1 and lines[0]["to_scan"] is False
    assert change_state(data_path, task.id, "queued", "running")
    assert change_state(data_path, task.id, "running", "done")
    write_family_file(folder, "M1", build_family_document("M1", [], {}))
    assert (
        requeue_family_joins(data_path, task.id, ["M1"], min_equal_trades=0.7)
        == "queued"
    )
    assert claim_join(data_path, task.id, "M1") is not None
    assert mark_join_ready(
        data_path,
        task.id,
        "M1",
        line_count=0,
        family_count=0,
        min_equal_trades=0.7,
    )
    with client_for_project(root) as client:
        payload = _get(
            client,
            f"/api/v1/searches/{task.id}/lines",
            {"page_size": "200"},
        )
        assert_lines_response(payload)
        assert len(payload["lines"]) == 1
        assert payload["lines"][0]["family_id"] is None
        families = _get(
            client,
            FAMILIES_PAGE.format(task.id),
            {"page_size": "200"},
        )
        assert_families_response(families)
        assert families["families"] == []
        assert families["total_families"] == 0


def test_opened_line_family_id_matches_family_lines(api_multi):
    from strategy_lab.mining.families.family_file import read_family_file
    from strategy_lab.mining.files.line_ids import parse_line_id
    from strategy_lab.storage.queue.tasks import get_task

    task = get_task(api_multi.data_path, api_multi.task_id)
    folder = api_multi.data_path / task.result_folder
    document = read_family_file(folder, "M5")
    chosen = None
    for family in document["families"]:
        for line_id in family["line_ids"]:
            parsed = parse_line_id(line_id)
            if parsed is not None and parsed[1] % 2 == 0:
                chosen = (family["id"], line_id)
                break
        if chosen is not None:
            break
    assert chosen is not None
    family_id, line_id = chosen
    with client_for_project(api_multi.root) as client:
        family_lines = client.get(
            FAMILY_LINES_PAGE.format(api_multi.task_id, family_id),
            params={"sweep": "true", "page_size": "200"},
        )
        assert family_lines.status_code == 200
        assert any(
            item["id"] == line_id and item["family_id"] == family_id
            for item in family_lines.json()["lines"]
        )
        opened = client.get(f"/api/v1/searches/{api_multi.task_id}/lines/{line_id}")
        assert opened.status_code == 200
        assert opened.json()["line"]["family_id"] == family_id
