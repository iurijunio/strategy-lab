import json

import pytest

from api_families_project import make_family_project
from api_families_support import (
    FAMILIES_PAGE,
    FAMILY_LINES_PAGE,
    assert_families_response,
    client_for_project,
)
from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.family_search import family_lines

BAD_FAMILY_IDS = [
    "bad",
    "M1",
    "M1-",
    "-0",
    "M1--1",
    "M0-0",
    "M1441-0",
    "M1-00",
    "M1-01",
    "M01-0",
    "M1-0-1",
    "1-0",
    "M1-x",
    "M1-%20",
    "%D9%A1",
    "%ED%A0%80",
    "9" * 5000 + "-0",
    "M1-" + "9" * 5000,
]
QUERY_ERRORS = [
    ("unknown_query", "bogus=1", "bogus"),
    ("repeated_sort", "sort=net&sort=median_fr", "sort"),
    ("repeated_page", "page=1&page=2", "page"),
    ("family_sort_net", "sort=net", "sort"),
    ("family_sort_parameter", "sort=parameters.level", "sort"),
    ("unknown_sort", "sort=bogus", "sort"),
    ("bad_order", "order=up", "order"),
    ("bad_page", "page=0", "page"),
    ("bad_page_size", "page_size=201", "page_size"),
    ("bad_direction", "direction=up", "direction"),
    ("bad_sweep", "sweep=yes", "sweep"),
    ("bad_weekday", "weekdays=funday", "weekdays"),
    ("bad_timeframe", "timeframe=M0", "timeframe"),
    ("bad_fr", "min_fr=nan", "min_fr"),
    ("bad_round", "round=0", "round"),
    ("invalid_utf8", "timeframe=%ED%A0%80", "timeframe"),
]


def _assert_error(response, status, code):
    assert response.status_code == status, response.text
    payload = response.json()
    assert payload["code"] == code
    assert type(payload["message"]) is str and payload["message"]
    assert type(payload["hint"]) is str and payload["hint"]
    assert "detail" not in payload
    return payload


def test_families_missing_task_and_bad_task_ids(tmp_path, monkeypatch):
    project = make_family_project(tmp_path, monkeypatch)
    with client_for_project(project.root) as client:
        missing = client.get(FAMILIES_PAGE.format(999))
        _assert_error(missing, 404, "task_not_found")
        missing_lines = client.get(FAMILY_LINES_PAGE.format(999, "M1-0"))
        _assert_error(missing_lines, 404, "task_not_found")
        for token in [
            "abc",
            "0",
            "-1",
            "01",
            "9223372036854775808",
            "9" * 5000,
        ]:
            for url in (
                f"/api/v1/searches/{token}/families",
                f"/api/v1/searches/{token}/families/M1-0/lines",
            ):
                payload = _assert_error(client.get(url), 400, "usage_error")
                assert payload["field"] == "task_id"


def test_families_query_errors(tmp_path, monkeypatch):
    project = make_family_project(tmp_path, monkeypatch)
    base = FAMILIES_PAGE.format(project.task_id)
    with client_for_project(project.root) as client:
        for name, query, field in QUERY_ERRORS:
            payload = _assert_error(client.get(f"{base}?{query}"), 400, "usage_error")
            assert payload["field"] == field, name
        for field in ("page", "page_size", "round", "min_trades"):
            payload = _assert_error(
                client.get(f"{base}?{field}={'9' * 4301}"),
                400,
                "usage_error",
            )
            assert payload["field"] == field
            assert "out of range" in payload["message"]
        unfinished = client.get(f"{base}?round=99")
        payload = _assert_error(unfinished, 409, "round_not_finished")
        assert payload["round"] == 99
        assert payload["hint"] == (
            "Wait for the round to finish or omit the round filter."
        )
        normal = client.get(
            base,
            params={"page": "+0001", "page_size": "00020"},
        )
        assert normal.status_code == 200
        assert_families_response(normal.json())
        beyond = client.get(
            f"{base}?page=9223372036854775808",
        )
        payload = _assert_error(beyond, 400, "usage_error")
        assert payload["field"] == "page"


def test_family_lines_query_errors(tmp_path, monkeypatch):
    project = make_family_project(tmp_path, monkeypatch)
    base = FAMILY_LINES_PAGE.format(project.task_id, "M1-0")
    with client_for_project(project.root) as client:
        for query, field in [
            ("bogus=1", "bogus"),
            ("sort=parameters.bogus", "sort"),
            ("sort=bogus", "sort"),
            ("page=1&page=2", "page"),
            ("page_size=201", "page_size"),
            ("min_fr=nan", "min_fr"),
        ]:
            payload = _assert_error(client.get(f"{base}?{query}"), 400, "usage_error")
            assert payload["field"] == field
        payload = _assert_error(
            client.get(f"{base}?page={'9' * 4301}"),
            400,
            "usage_error",
        )
        assert payload["field"] == "page"
        unfinished = client.get(f"{base}?round=99")
        payload = _assert_error(unfinished, 409, "round_not_finished")
        assert payload["round"] == 99
        huge = client.get(f"{base}?page=9223372036854775807&page_size=200")
        assert huge.status_code == 200
        assert huge.json()["lines"] == []
        assert huge.json()["page"] == 9223372036854775807


@pytest.mark.parametrize("family_id", BAD_FAMILY_IDS)
def test_malformed_family_ids_are_family_not_found(tmp_path, monkeypatch, family_id):
    project = make_family_project(tmp_path, monkeypatch)
    with client_for_project(project.root) as client:
        response = client.get(
            f"/api/v1/searches/{project.task_id}/families/{family_id}/lines"
        )
    payload = _assert_error(response, 404, "family_not_found")
    assert set(payload) == {"code", "message", "hint"}


def test_family_id_with_accent_and_surrogate_is_family_not_found(tmp_path, monkeypatch):
    project = make_family_project(tmp_path, monkeypatch)
    with pytest.raises(SlabError) as caught:
        family_lines(project.root, project.task_id, "\u00e9\ud800")
    assert caught.value.code == "family_not_found"
    assert "\u00e9\\ud800" in caught.value.message


def test_unknown_and_not_ready_family_ids(tmp_path, monkeypatch):
    project = make_family_project(
        tmp_path,
        monkeypatch,
        states={"M1": "ready", "M5": "failed"},
    )
    with client_for_project(project.root) as client:
        for family_id in ("M1-999", "M5-0", "M9-0"):
            response = client.get(FAMILY_LINES_PAGE.format(project.task_id, family_id))
            _assert_error(response, 404, "family_not_found")


def test_family_file_errors_have_stable_codes(tmp_path, monkeypatch):
    project = make_family_project(tmp_path, monkeypatch)
    path = project.folder / "M1.families.json"
    original = path.read_bytes()
    families_url = FAMILIES_PAGE.format(project.task_id)
    lines_url = FAMILY_LINES_PAGE.format(project.task_id, "M1-0")
    with client_for_project(project.root) as client:
        path.unlink()
        for url in (families_url, lines_url):
            payload = _assert_error(client.get(url), 404, "family_file_not_found")
            assert type(payload.get("file")) is str
        path.write_bytes(b"{broken")
        for url in (families_url, lines_url):
            _assert_error(client.get(url), 500, "family_file_corrupted")
        document = json.loads(original.decode("utf-8"))
        document["schema_version"] = 999
        path.write_text(json.dumps(document), encoding="utf-8")
        for url in (families_url, lines_url):
            _assert_error(client.get(url), 500, "family_format_unsupported")
        path.write_bytes(original)
        ok = client.get(families_url, params={"page_size": "200"})
        assert ok.status_code == 200
        assert_families_response(ok.json())
