from api_results_support import (
    assert_error,
    assert_lines_response,
    client_for_project,
    filter_options,
    reference_page,
    run_cli,
)

from line_support import make_task_project_for_hand

from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task, update_task


def _lines_url(task_id):
    return f"/api/v1/searches/{task_id}/lines"


def test_lines_fields_types_and_pages(api_multi):
    expected = api_multi.lines
    task = get_task(api_multi.data_path, api_multi.task_id)
    finished = [
        row
        for row in list_rounds(api_multi.data_path, api_multi.task_id)
        if row.state == "done"
    ]
    with client_for_project(api_multi.root) as client:
        response = client.get(
            _lines_url(api_multi.task_id),
            params={"page_size": "200"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert_lines_response(payload)
        assert payload["task_id"] == api_multi.task_id
        assert payload["strategy"] == task.strategy
        assert payload["instrument"] == task.instrument
        assert payload["rounds_finished"] == len(finished)
        assert payload["rounds_total"] == task.total_rounds
        assert payload["total_lines"] == len(expected)
        assert payload["page"] == 1
        assert payload["page_size"] == 200
        total_pages = (len(expected) + 199) // 200 if expected else 0
        assert payload["total_pages"] == total_pages
        expected_page, _, _ = reference_page(expected, {}, page=1, page_size=200)
        assert payload["lines"] == expected_page
        assert all(
            (item["family_id"] is None) == (not item["to_scan"])
            for item in payload["lines"]
        )

        default = client.get(_lines_url(api_multi.task_id))
        assert default.status_code == 200
        default_payload = default.json()
        assert_lines_response(default_payload)
        assert default_payload["page"] == 1
        assert default_payload["page_size"] == 20
        default_lines, _, default_pages = reference_page(
            expected, {}, page=1, page_size=20
        )
        assert default_payload["lines"] == default_lines
        assert default_payload["total_pages"] == default_pages

        second = client.get(
            _lines_url(api_multi.task_id),
            params={"page": "2"},
        )
        assert second.status_code == 200
        second_payload = second.json()
        assert_lines_response(second_payload)
        second_lines, _, _ = reference_page(expected, {}, page=2, page_size=20)
        assert second_payload["lines"] == second_lines
        assert second_payload["page"] == 2

        beyond = client.get(
            _lines_url(api_multi.task_id),
            params={"page": str(default_pages + 1)},
        )
        assert beyond.status_code == 200
        beyond_payload = beyond.json()
        assert_lines_response(beyond_payload)
        assert beyond_payload["lines"] == []
        assert beyond_payload["total_lines"] == len(expected)
        assert beyond_payload["page"] == default_pages + 1

        huge = 9223372036854775807
        despite = client.get(
            _lines_url(api_multi.task_id),
            params={"page": str(huge), "page_size": "200"},
        )
        assert despite.status_code == 200
        despite_payload = despite.json()
        assert_lines_response(despite_payload)
        assert despite_payload["page"] == huge
        assert despite_payload["lines"] == []


def test_lines_filters_sorting_and_pages_match_reference(api_multi):
    expected = api_multi.lines
    lines = expected
    first = lines[0]
    rounds = sorted({item["round"] for item in lines})
    weeks = ",".join(first["weekdays"][:2])
    fr_values = sorted(item["best_fr"] for item in lines)
    trade_values = sorted(item["trades"] for item in lines)
    net_values = sorted(item["net"] for item in lines)
    filter_cases = [
        ("round", {"round": str(rounds[0])}),
        ("timeframe_many", {"timeframe": "M5,M15"}),
        ("timeframe_one", {"timeframe": "M15"}),
        ("direction_long", {"direction": "long"}),
        ("direction_both", {"direction": "both"}),
        ("weekdays", {"weekdays": weeks}),
        ("start_from", {"start_from": "00:00"}),
        ("start_from_line", {"start_from": first["window"]["start"]}),
        ("end_until", {"end_until": "24:00"}),
        ("end_until_line", {"end_until": first["window"]["end"]}),
        ("min_fr", {"min_fr": repr(fr_values[len(fr_values) // 2])}),
        ("min_trades", {"min_trades": str(trade_values[len(trade_values) // 2])}),
        ("min_net", {"min_net": repr(net_values[len(net_values) // 2])}),
        ("sweep_true", {"sweep": "true"}),
        ("sweep_false", {"sweep": "false"}),
    ]
    with client_for_project(api_multi.root) as client:
        for name, query in filter_cases:
            params = {**query, "page_size": "200"}
            response = client.get(
                _lines_url(api_multi.task_id),
                params=params,
            )
            assert response.status_code == 200, (name, response.text)
            payload = response.json()
            assert_lines_response(payload)
            reference, total, pages = reference_page(
                expected,
                filter_options(query),
                page=1,
                page_size=200,
            )
            assert payload["lines"] == reference, name
            assert payload["total_lines"] == total, name
            assert payload["total_pages"] == pages, name

        sort_columns = [
            "round",
            "timeframe",
            "direction",
            "stop_type",
            "exit_mode",
            "stop",
            "target",
            "window.start",
            "window.end",
            "weekdays",
            "trades",
            "net",
            "drawdown",
            "best_fr",
            "median_fr",
            "members",
            "parameters.channel_period",
            "parameters.offset_ticks",
            "parameters.min_width_points",
        ]
        for column in sort_columns:
            for order in ("asc", "desc"):
                query = {
                    "sort": column,
                    "order": order,
                    "page_size": "200",
                }
                response = client.get(
                    _lines_url(api_multi.task_id),
                    params=query,
                )
                assert response.status_code == 200, (column, order)
                payload = response.json()
                reference, total, _ = reference_page(
                    expected,
                    {},
                    sort=column,
                    order=order,
                    page=1,
                    page_size=200,
                )
                assert payload["lines"] == reference, (column, order)
                assert payload["total_lines"] == total, (column, order)

        for column in ("median_fr", "direction", "stop_type", "stop"):
            query = {
                "sort": column,
                "order": "desc",
                "page_size": "7",
            }
            _, total, pages = reference_page(
                expected,
                {},
                sort=column,
                order="desc",
                page=1,
                page_size=7,
            )
            collected = []
            for page in range(1, pages + 2):
                response = client.get(
                    _lines_url(api_multi.task_id),
                    params={**query, "page": str(page)},
                )
                assert response.status_code == 200
                payload = response.json()
                expected_page, _, _ = reference_page(
                    expected,
                    {},
                    sort=column,
                    order="desc",
                    page=page,
                    page_size=7,
                )
                assert payload["lines"] == expected_page, (column, page)
                collected.extend(payload["lines"])
            assert len(collected) == total
            assert len({item["id"] for item in collected}) == total


def test_lines_api_values_equal_cli_results_without_rounding(api_multi, capsys):
    with client_for_project(api_multi.root) as client:
        response = client.get(
            _lines_url(api_multi.task_id),
            params={"page": "1", "page_size": "20"},
        )
    assert response.status_code == 200
    api_payload = response.json()
    cli_payload = run_cli(
        capsys,
        [
            "search",
            "results",
            str(api_multi.task_id),
            "--page",
            "1",
            "--page-size",
            "20",
        ],
        api_multi.root,
    )
    for field in (
        "task_id",
        "strategy",
        "instrument",
        "rounds_finished",
        "rounds_total",
        "total_lines",
        "page",
        "page_size",
        "total_pages",
    ):
        assert api_payload[field] == cli_payload[field], field
    assert api_payload["lines"] == cli_payload["lines"]


def test_unfinished_search_returns_finished_rounds(tmp_path, monkeypatch):
    root, data_path, task, _, _, _ = make_task_project_for_hand(tmp_path, monkeypatch)
    update_task(data_path, task.id, total_rounds=2)
    with client_for_project(root) as client:
        response = client.get(_lines_url(task.id))
        assert response.status_code == 200
        payload = response.json()
        assert_lines_response(payload)
        assert payload["rounds_finished"] == 1
        assert payload["rounds_total"] == 2
        assert payload["total_lines"] == len(payload["lines"])
        assert payload["total_lines"] >= 1
        pending = client.get(_lines_url(task.id), params={"round": "2"})
        error = assert_error(pending, 409, "round_not_finished")
        assert error["round"] == 2
