import pytest

from attempts_support import (
    assert_attempts_types,
    seed_standard_attempts,
)
from api_results_support import (
    assert_error,
    client_for_project,
    run_cli,
)
from job_support import make_project

QUERY_ERRORS = [
    ("unknown", "bogus=1", "bogus"),
    ("repeated_strategy", "strategy=s1&strategy=s2", "strategy"),
    ("repeated_instrument", "instrument=alpha&instrument=beta", "instrument"),
    ("repeated_page", "page=1&page=2", "page"),
    ("repeated_page_size", "page_size=1&page_size=2", "page_size"),
    ("page_zero", "page=0", "page"),
    ("page_negative", "page=-1", "page"),
    ("page_text", "page=x", "page"),
    ("page_huge", "page=99999999999999999999", "page"),
    ("page_above_int64", "page=9223372036854775808", "page"),
    ("page_unicode", "page=%D9%A1", "page"),
    ("page_size_zero", "page_size=0", "page_size"),
    ("page_size_negative", "page_size=-1", "page_size"),
    ("page_size_text", "page_size=x", "page_size"),
    ("page_size_high", "page_size=201", "page_size"),
    ("page_size_huge", "page_size=99999999999999999999", "page_size"),
    ("page_size_above_int64", "page_size=9223372036854775808", "page_size"),
    ("page_size_unicode", "page_size=%D9%A1", "page_size"),
]


def _project(tmp_path, name="attempts"):
    project = make_project(tmp_path, candles=False, marker=False, name=name)
    seed_standard_attempts(project.data_path)
    return project


def test_attempts_list_fields_types_pages_filters_and_totals(tmp_path):
    project = _project(tmp_path)
    with client_for_project(project.root) as client:
        response = client.get("/api/v1/attempts")
        assert response.status_code == 200
        payload = response.json()
        assert_attempts_types(payload)
        assert payload["total"] == 5
        assert payload["total_pages"] == 1
        assert payload["page"] == 1
        assert payload["page_size"] == 20
        assert payload["strategy"] is None
        assert payload["instrument"] is None
        assert [item["tests"] for item in payload["attempts"]] == [10, 20, 30, 40, 50]
        assert payload["totals"] == {
            "tests": 150,
            "regions_evaluated": 150,
            "tests_without_acceptable_region": 5,
            "sharpe_count": 25,
        }
        assert payload["attempts"][0]["sharpe_mean"] == 0.123456789012345
        assert payload["attempts"][4]["sharpe_mean"] is None
        assert payload["attempts"][4]["sharpe_variance"] is None
        assert payload["attempts"][4]["sharpe_best"] is None
        assert payload["attempts"][0]["attempt_date"] == "2026-01-02"

        for page, expected in ((1, [10, 20]), (2, [30, 40]), (3, [50])):
            paged = client.get(
                "/api/v1/attempts",
                params={"page": str(page), "page_size": "2"},
            )
            assert paged.status_code == 200
            paged_payload = paged.json()
            assert_attempts_types(paged_payload)
            assert [item["tests"] for item in paged_payload["attempts"]] == expected
            assert paged_payload["page"] == page
            assert paged_payload["page_size"] == 2
            assert paged_payload["total"] == 5
            assert paged_payload["total_pages"] == 3

        beyond = client.get(
            "/api/v1/attempts",
            params={"page": "4", "page_size": "2"},
        )
        assert beyond.status_code == 200
        beyond_payload = beyond.json()
        assert_attempts_types(beyond_payload)
        assert beyond_payload["attempts"] == []
        assert beyond_payload["page"] == 4
        assert beyond_payload["total"] == 5
        assert beyond_payload["total_pages"] == 3

        huge = 9223372036854775807
        despite = client.get(
            "/api/v1/attempts",
            params={"page": str(huge), "page_size": "200"},
        )
        assert despite.status_code == 200
        despite_payload = despite.json()
        assert_attempts_types(despite_payload)
        assert despite_payload["page"] == huge
        assert despite_payload["attempts"] == []

        filtered = client.get(
            "/api/v1/attempts",
            params={"strategy": "s1", "instrument": "alpha", "page_size": "10"},
        )
        assert filtered.status_code == 200
        filtered_payload = filtered.json()
        assert_attempts_types(filtered_payload)
        assert [item["tests"] for item in filtered_payload["attempts"]] == [10, 20]
        assert filtered_payload["total"] == 2
        assert filtered_payload["strategy"] == "s1"
        assert filtered_payload["instrument"] == "alpha"
        assert filtered_payload["totals"] == {
            "tests": 30,
            "regions_evaluated": 60,
            "tests_without_acceptable_region": 2,
            "sharpe_count": 10,
        }

        by_strategy = client.get(
            "/api/v1/attempts",
            params={"strategy": "s1"},
        ).json()
        assert [item["tests"] for item in by_strategy["attempts"]] == [10, 20, 50]
        assert by_strategy["total"] == 3
        assert by_strategy["instrument"] is None
        by_instrument = client.get(
            "/api/v1/attempts",
            params={"instrument": "beta"},
        ).json()
        assert [item["tests"] for item in by_instrument["attempts"]] == [40, 50]
        assert by_instrument["strategy"] is None
        empty = client.get(
            "/api/v1/attempts",
            params={"strategy": "none"},
        )
        assert empty.status_code == 200
        empty_payload = empty.json()
        assert_attempts_types(empty_payload)
        assert empty_payload["attempts"] == []
        assert empty_payload["total"] == 0
        assert empty_payload["total_pages"] == 0
        assert empty_payload["totals"] == {
            "tests": 0,
            "regions_evaluated": 0,
            "tests_without_acceptable_region": 0,
            "sharpe_count": 0,
        }


def test_attempts_list_values_equal_cli_without_rounding(tmp_path, capsys):
    project = _project(tmp_path)
    with client_for_project(project.root) as client:
        default = client.get("/api/v1/attempts")
        filtered = client.get(
            "/api/v1/attempts",
            params={"strategy": "s1", "page": "1", "page_size": "2"},
        )
    assert default.status_code == 200
    assert filtered.status_code == 200
    cli_default = run_cli(capsys, ["attempts", "list"], project.root)
    assert default.json() == cli_default
    cli_filtered = run_cli(
        capsys,
        [
            "attempts",
            "list",
            "--strategy",
            "s1",
            "--page",
            "1",
            "--page-size",
            "2",
        ],
        project.root,
    )
    assert filtered.json() == cli_filtered


@pytest.mark.parametrize(
    ("query", "field"),
    [case[1:] for case in QUERY_ERRORS],
    ids=[case[0] for case in QUERY_ERRORS],
)
def test_attempts_invalid_queries_are_usage_error(client, query, field):
    response = client.get(f"/api/v1/attempts?{query}")
    payload = assert_error(response, 400, "usage_error")
    assert payload["field"] == field
    assert field in payload["message"]


@pytest.mark.parametrize("field", ["page", "page_size"])
def test_attempts_int64_above_maximum_is_out_of_range(client, field):
    response = client.get(f"/api/v1/attempts?{field}=9223372036854775808")
    payload = assert_error(response, 400, "usage_error")
    assert payload["field"] == field
    assert "out of range" in payload["message"]


def test_attempts_query_invalid_utf8_bytes_do_not_crash(client):
    response = client.get("/api/v1/attempts?strategy=%ED%A0%80")
    assert response.status_code == 200
    payload = response.json()
    assert_attempts_types(payload)
    assert payload["strategy"] == "\ufffd\ufffd\ufffd"
    assert payload["attempts"] == []


def test_attempts_list_without_database_is_empty_and_creates_nothing(
    client, project, snapshot
):
    before = snapshot(project)
    response = client.get("/api/v1/attempts")
    assert response.status_code == 200
    payload = response.json()
    assert_attempts_types(payload)
    assert payload["attempts"] == []
    assert payload["total"] == 0
    assert payload["total_pages"] == 0
    assert payload["page"] == 1
    assert payload["page_size"] == 20
    assert payload["strategy"] is None
    assert payload["instrument"] is None
    assert payload["totals"] == {
        "tests": 0,
        "regions_evaluated": 0,
        "tests_without_acceptable_region": 0,
        "sharpe_count": 0,
    }
    assert snapshot(project) == before
