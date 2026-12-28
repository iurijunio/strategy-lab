import pytest

from api_families_project import make_family_project
from api_families_reference import ready_timeframes, reference_families
from api_families_support import (
    FAMILIES_PAGE,
    assert_families_response,
    client_for_project,
)


def _get(client, path, params=None):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_families_fields_types_and_pages(tmp_path, monkeypatch):
    project = make_family_project(tmp_path, monkeypatch)
    ready = ready_timeframes(project)
    url = FAMILIES_PAGE.format(project.task_id)
    with client_for_project(project.root) as client:
        payload = _get(client, url, {"page_size": "200"})
        assert_families_response(payload)
        expected, total, pages = reference_families(
            project, ready, page=1, page_size=200
        )
        assert payload["task_id"] == project.task_id
        assert payload["rounds_finished"] == len(project.job.plan.rounds)
        assert payload["rounds_total"] == len(project.job.plan.rounds)
        assert payload["total_families"] == total == 14
        assert payload["page"] == 1
        assert payload["page_size"] == 200
        assert payload["total_pages"] == pages == 1
        assert payload["families"] == expected
        for item in payload["families"]:
            assert "line_ids" not in item
            assert "cover_line_id" not in item
        default = _get(client, url)
        assert_families_response(default)
        expected_default, _, default_pages = reference_families(
            project, ready, page=1, page_size=20
        )
        assert default["page"] == 1 and default["page_size"] == 20
        assert default["families"] == expected_default
        assert default["total_pages"] == default_pages
        small_pages = (total + 2) // 3
        collected = []
        for page in range(1, small_pages + 2):
            body = _get(client, url, {"page": str(page), "page_size": "3"})
            assert_families_response(body)
            expected_page, _, total_pages = reference_families(
                project, ready, page=page, page_size=3
            )
            assert body["families"] == expected_page
            assert body["total_pages"] == total_pages
            collected.extend(body["families"])
        assert len(collected) == total
        assert len({item["id"] for item in collected}) == total
        huge = 9223372036854775807
        beyond = _get(
            client,
            url,
            {"page": str(huge), "page_size": "200"},
        )
        assert beyond["page"] == huge
        assert beyond["families"] == []
        assert beyond["total_families"] == total


def test_families_filters_sorting_and_ties(tmp_path, monkeypatch):
    project = make_family_project(tmp_path, monkeypatch)
    ready = ready_timeframes(project)
    url = FAMILIES_PAGE.format(project.task_id)
    filters = [
        {"round": "1"},
        {"timeframe": "M5"},
        {"timeframe": "M1,M5"},
        {"direction": "short"},
        {"weekdays": "tue"},
        {"weekdays": "mon,tue"},
        {"start_from": "10:00"},
        {"end_until": "11:00"},
        {"min_fr": "5"},
        {"min_trades": "30"},
        {"min_net": "12"},
        {"sweep": "true"},
        {"round": "2", "direction": "long", "weekdays": "tue"},
    ]
    with client_for_project(project.root) as client:
        for query in filters:
            params = {**query, "page_size": "200"}
            payload = _get(client, url, params)
            assert_families_response(payload)
            expected, total, pages = reference_families(
                project, ready, query, page=1, page_size=200
            )
            assert payload["families"] == expected, query
            assert payload["total_families"] == total, query
            assert payload["total_pages"] == pages, query
        for column in ("timeframe", "lines", "best_fr", "median_fr"):
            for order in ("asc", "desc"):
                params = {"sort": column, "order": order, "page_size": "200"}
                payload = _get(client, url, params)
                expected, _, _ = reference_families(
                    project,
                    ready,
                    sort=column,
                    order=order,
                    page=1,
                    page_size=200,
                )
                assert payload["families"] == expected, (column, order)
                items = payload["families"]
                seen_tie = False
                start = 0
                while start < len(items):
                    value = items[start][column]
                    end = start + 1
                    while end < len(items) and items[end][column] == value:
                        end += 1
                    if end - start > 1:
                        seen_tie = True
                        group = items[start:end]
                        keys = [
                            (
                                int(item["timeframe"][1:]),
                                int(item["id"].split("-")[1]),
                            )
                            for item in group
                        ]
                        assert keys == sorted(keys), (column, order)
                    start = end
                if column in ("lines", "best_fr", "median_fr"):
                    assert seen_tie, (column, order)


def test_families_two_filters_on_different_lines_hide_family(tmp_path, monkeypatch):
    project = make_family_project(tmp_path, monkeypatch)
    url = FAMILIES_PAGE.format(project.task_id)
    with client_for_project(project.root) as client:
        hidden = _get(
            client,
            url,
            {"min_fr": "5", "min_trades": "30", "page_size": "200"},
        )
        assert all(item["id"] != "M1-0" for item in hidden["families"])
        only_fr = _get(client, url, {"min_fr": "5", "page_size": "200"})
        assert any(item["id"] == "M1-0" for item in only_fr["families"])
        only_trades = _get(
            client,
            url,
            {"min_trades": "30", "page_size": "200"},
        )
        assert any(item["id"] == "M1-0" for item in only_trades["families"])
        filtered = _get(
            client,
            url,
            {"direction": "long", "weekdays": "tue", "page_size": "200"},
        )
        expected, _, _ = reference_families(
            project,
            ready_timeframes(project),
            {"direction": "long", "weekdays": "tue"},
            page=1,
            page_size=200,
        )
        assert filtered["families"] == expected


@pytest.mark.parametrize(
    "state",
    ["missing", "waiting", "queued", "running", "failed"],
)
def test_families_ignore_timeframes_not_ready(tmp_path, monkeypatch, state):
    project = make_family_project(
        tmp_path,
        monkeypatch,
        states={"M1": "ready", "M5": state},
        name=f"state-{state}",
    )
    assert (project.folder / "M5.families.json").is_file()
    ready = ready_timeframes(project)
    assert ready == {"M1"}
    with client_for_project(project.root) as client:
        payload = _get(
            client,
            FAMILIES_PAGE.format(project.task_id),
            {"page_size": "200"},
        )
        assert_families_response(payload)
        expected, total, _ = reference_families(project, ready, page=1, page_size=200)
        assert payload["families"] == expected
        assert payload["total_families"] == total
        assert all(item["timeframe"] == "M1" for item in payload["families"])
        lines = _get(
            client,
            f"/api/v1/searches/{project.task_id}/lines",
            {"timeframe": "M5", "page_size": "200"},
        )
        assert lines["lines"]
        assert all(item["family_id"] is None for item in lines["lines"])
        missing = client.get(f"/api/v1/searches/{project.task_id}/families/M5-0/lines")
        assert missing.status_code == 404
        assert missing.json()["code"] == "family_not_found"
        m1_lines = _get(
            client,
            f"/api/v1/searches/{project.task_id}/families/M1-0/lines",
            {"page_size": "200"},
        )
        assert all(item["family_id"] == "M1-0" for item in m1_lines["lines"])
