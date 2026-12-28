from api_families_project import make_family_project
from api_families_reference import (
    expected_family_map,
    expected_line,
    ready_timeframes,
    reference_family_lines,
)
from api_families_support import (
    FAMILY_LINES_PAGE,
    assert_lines_response,
    client_for_project,
    reference_page,
    run_cli,
)


def _get(client, path, params=None):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_family_lines_filters_sorting_pages_and_frame(tmp_path, monkeypatch):
    project = make_family_project(tmp_path, monkeypatch)
    ready = ready_timeframes(project)
    url = FAMILY_LINES_PAGE.format(project.task_id, "M1-0")
    queries = [
        {},
        {"round": "1"},
        {"round": "2"},
        {"direction": "long"},
        {"weekdays": "tue"},
        {"start_from": "10:00"},
        {"end_until": "11:00"},
        {"min_fr": "5"},
        {"min_trades": "30"},
        {"min_net": "12"},
        {"sweep": "true"},
        {"timeframe": "M5"},
        {"round": "1", "min_trades": "40"},
    ]
    with client_for_project(project.root) as client:
        for query in queries:
            payload = _get(client, url, {**query, "page_size": "200"})
            assert_lines_response(payload)
            expected, total, pages = reference_family_lines(
                project, ready, "M1-0", query, page=1, page_size=200
            )
            assert payload["lines"] == expected, query
            assert payload["total_lines"] == total, query
            assert payload["total_pages"] == pages, query
            assert payload["page"] == 1
            assert payload["page_size"] == 200
        columns = [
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
            "parameters.level",
        ]
        for column in columns:
            for order in ("asc", "desc"):
                payload = _get(
                    client,
                    url,
                    {"sort": column, "order": order, "page_size": "200"},
                )
                expected, _, _ = reference_family_lines(
                    project,
                    ready,
                    "M1-0",
                    sort=column,
                    order=order,
                    page=1,
                    page_size=200,
                )
                assert payload["lines"] == expected, (column, order)
        collected = []
        for page in (1, 2, 3):
            payload = _get(client, url, {"page": str(page), "page_size": "1"})
            expected, total, pages = reference_family_lines(
                project, ready, "M1-0", page=page, page_size=1
            )
            assert payload["lines"] == expected
            assert payload["total_lines"] == total == 2
            assert payload["total_pages"] == pages == 2
            collected.extend(payload["lines"])
        assert len(collected) == 2


def test_line_answers_carry_family_id_for_ready_joins(tmp_path, monkeypatch, capsys):
    project = make_family_project(tmp_path, monkeypatch)
    ready = ready_timeframes(project)
    family_map = expected_family_map(project, ready)
    expected = [expected_line(line, family_map) for line in project.lines]
    page, total, pages = reference_page(expected, {}, page=1, page_size=200)
    url = f"/api/v1/searches/{project.task_id}/lines"
    with client_for_project(project.root) as client:
        payload = _get(client, url, {"page_size": "200"})
        assert_lines_response(payload)
        assert payload["lines"] == page
        assert payload["total_lines"] == total
        assert payload["total_pages"] == pages
        assert any(item["family_id"] for item in payload["lines"])
    cli = run_cli(
        capsys,
        [
            "search",
            "results",
            str(project.task_id),
            "--page-size",
            "200",
        ],
        project.root,
    )
    assert cli["lines"] == page
