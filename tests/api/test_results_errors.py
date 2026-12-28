import shutil

import pytest

from api_results_support import (
    assert_error,
    assert_lines_response,
    client_for_project,
)

ERROR_QUERIES = [
    ("repeated_sort", "sort=net&sort=median_fr", "sort"),
    ("repeated_page", "page=1&page=2", "page"),
    ("repeated_timeframe", "timeframe=M5&timeframe=M15", "timeframe"),
    ("unknown_query", "bogus=1", "bogus"),
    ("invalid_utf8_timeframe", "timeframe=%ED%A0%80", "timeframe"),
    ("unknown_sort", "sort=bogus", "sort"),
    ("unknown_parameter", "sort=parameters.bogus", "sort"),
    ("empty_parameter", "sort=parameters.", "sort"),
    ("unknown_timeframe", "timeframe=M0", "timeframe"),
    ("unknown_timeframe_text", "timeframe=five", "timeframe"),
    ("timeframe_range", "timeframe=M1441", "timeframe"),
    ("repeated_timeframe_list", "timeframe=M5,M5", "timeframe"),
    ("empty_timeframe", "timeframe=M5,", "timeframe"),
    ("unknown_weekday", "weekdays=funday", "weekdays"),
    ("repeated_weekday_list", "weekdays=mon,mon", "weekdays"),
    ("empty_weekday", "weekdays=mon,", "weekdays"),
    ("time_short_hour", "start_from=9:00", "start_from"),
    ("time_bad_minute", "end_until=10:60", "end_until"),
    ("time_bad_hour", "end_until=25:00", "end_until"),
    ("time_text", "start_from=noon", "start_from"),
    ("non_finite_fr_nan", "min_fr=nan", "min_fr"),
    ("non_finite_fr_inf", "min_fr=inf", "min_fr"),
    ("non_finite_fr_negative", "min_fr=-inf", "min_fr"),
    ("non_finite_fr_overflow", "min_fr=1e999", "min_fr"),
    ("non_finite_net", "min_net=-inf", "min_net"),
    ("bad_fr", "min_fr=abc", "min_fr"),
    ("bad_net", "min_net=", "min_net"),
    ("bad_trades_float", "min_trades=1.5", "min_trades"),
    ("bad_trades_huge", "min_trades=99999999999999999999", "min_trades"),
    ("bad_direction", "direction=up", "direction"),
    ("bad_order", "order=up", "order"),
    ("bad_sweep", "sweep=yes", "sweep"),
    ("bad_round_zero", "round=0", "round"),
    ("bad_round_negative", "round=-1", "round"),
    ("bad_round_text", "round=one", "round"),
    ("bad_round_huge", "round=99999999999999999999", "round"),
    ("bad_page_zero", "page=0", "page"),
    ("bad_page_negative", "page=-1", "page"),
    ("bad_page_text", "page=x", "page"),
    ("bad_page_huge", "page=99999999999999999999", "page"),
    ("bad_page_unicode", "page=%D9%A1", "page"),
    ("bad_page_size_zero", "page_size=0", "page_size"),
    ("bad_page_size_negative", "page_size=-1", "page_size"),
    ("bad_page_size_high", "page_size=201", "page_size"),
    ("bad_page_size_text", "page_size=x", "page_size"),
    ("bad_page_size_huge", "page_size=99999999999999999999", "page_size"),
    ("bad_page_size_unicode", "page_size=%D9%A1", "page_size"),
]
BAD_TASK_IDS = [
    "abc",
    "0",
    "-1",
    "01",
    "+1",
    "1.0",
    "1%20",
    "%D9%A1",
    "9223372036854775808",
    "9" * 30,
    "9" * 5000,
]


@pytest.mark.parametrize(
    ("query", "field"),
    [case[1:] for case in ERROR_QUERIES],
    ids=[case[0] for case in ERROR_QUERIES],
)
def test_lines_invalid_queries_are_usage_error(api_multi, query, field):
    url = f"/api/v1/searches/{api_multi.task_id}/lines?{query}"
    with client_for_project(api_multi.root) as client:
        response = client.get(url)
    payload = assert_error(response, 400, "usage_error")
    assert payload["field"] == field
    assert field in payload["message"]


@pytest.mark.parametrize("field", ["page", "page_size", "round", "min_trades"])
def test_lines_huge_integer_text_is_out_of_range(api_multi, field):
    value = "9" * 4301
    url = f"/api/v1/searches/{api_multi.task_id}/lines?{field}={value}"
    with client_for_project(api_multi.root) as client:
        response = client.get(url)
    payload = assert_error(response, 400, "usage_error")
    assert payload["field"] == field
    assert "out of range" in payload["message"]


@pytest.mark.parametrize("field", ["page", "page_size", "round", "min_trades"])
def test_lines_huge_zero_padded_integer_is_out_of_range(api_multi, field):
    value = "0" * 4301 + "1"
    url = f"/api/v1/searches/{api_multi.task_id}/lines?{field}={value}"
    with client_for_project(api_multi.root) as client:
        response = client.get(url)
    payload = assert_error(response, 400, "usage_error")
    assert payload["field"] == field
    assert "out of range" in payload["message"]


def test_lines_integer_signs_and_leading_zeros_still_work(api_multi):
    round_number = api_multi.lines[0]["round"]
    params = {
        "page": "+0001",
        "page_size": "00020",
        "round": f"+0{round_number}",
        "min_trades": "-0005",
    }
    with client_for_project(api_multi.root) as client:
        response = client.get(
            f"/api/v1/searches/{api_multi.task_id}/lines",
            params=params,
        )
    assert response.status_code == 200
    payload = response.json()
    assert payload["page"] == 1
    assert payload["page_size"] == 20
    assert payload["lines"]
    assert all(line["round"] == round_number for line in payload["lines"])


def test_lines_very_long_float_text_never_crashes(api_multi):
    url = f"/api/v1/searches/{api_multi.task_id}/lines"
    overflow = "9" * 4301
    tiny = "0." + "0" * 4300 + "1"
    with client_for_project(api_multi.root) as client:
        for field in ("min_fr", "min_net"):
            response = client.get(url, params={field: overflow})
            payload = assert_error(response, 400, "usage_error")
            assert payload["field"] == field
        for field in ("min_fr", "min_net"):
            response = client.get(
                url,
                params={field: tiny, "page_size": "1"},
            )
            assert response.status_code == 200
            assert response.json()["page_size"] == 1


def test_task_id_above_int64_is_out_of_range(client):
    response = client.get("/api/v1/searches/9223372036854775808/lines")
    payload = assert_error(response, 400, "usage_error")
    assert payload["field"] == "task_id"
    assert "out of range" in payload["message"]


@pytest.mark.parametrize("token", BAD_TASK_IDS)
def test_bad_task_ids_are_usage_error_on_both_routes(client, token):
    lines = client.get(f"/api/v1/searches/{token}/lines")
    payload = assert_error(lines, 400, "usage_error")
    assert payload["field"] == "task_id"
    opened = client.get(f"/api/v1/searches/{token}/lines/1-0")
    payload = assert_error(opened, 400, "usage_error")
    assert payload["field"] == "task_id"


def test_lines_missing_task_and_unfinished_round(api_multi):
    with client_for_project(api_multi.root) as client:
        missing = client.get("/api/v1/searches/999/lines")
        assert_error(missing, 404, "task_not_found")
        pending = client.get(
            f"/api/v1/searches/{api_multi.task_id}/lines",
            params={"round": "99"},
        )
        payload = assert_error(pending, 409, "round_not_finished")
        assert payload["round"] == 99
        assert (
            payload["hint"] == "Wait for the round to finish or omit the round filter."
        )


def test_lines_corrupted_and_missing_round_files(tmp_path, api_multi):
    copy_root = tmp_path / "broken"
    shutil.copytree(api_multi.root, copy_root)
    target = sorted((copy_root / "data" / "searches").rglob("*.lines.parquet"))[0]
    original = target.read_bytes()
    url = f"/api/v1/searches/{api_multi.task_id}/lines"
    with client_for_project(copy_root) as client:
        target.write_bytes(b"broken")
        corrupted = client.get(url)
        payload = assert_error(corrupted, 500, "round_file_corrupted")
        assert type(payload["round"]) is int
        assert type(payload["round_key"]) is str
        target.write_bytes(original)
        target.unlink()
        missing = client.get(url)
        payload = assert_error(missing, 404, "round_file_not_found")
        assert type(payload["round"]) is int
        assert type(payload["round_key"]) is str


def test_lines_query_memory_limit_mapping(client, monkeypatch):
    import strategy_lab.jobs.manage.results as results_module

    def failing(*args, **kwargs):
        from strategy_lab.errors import SlabError

        raise SlabError("query_memory_limit", "Out of memory.", "Free memory.")

    monkeypatch.setattr(results_module, "search_lines", failing)
    response = client.get("/api/v1/searches/1/lines")
    payload = assert_error(response, 500, "query_memory_limit")
    assert set(payload) == {"code", "message", "hint"}
    assert payload["hint"] == (
        "Close other programs using memory, narrow the query or free space "
        "in the system temp folder."
    )


@pytest.mark.parametrize(
    "line_id",
    [
        "bad",
        "1",
        "1-",
        "-1-0",
        "01-0",
        "1-00",
        "+1-0",
        "1-x",
        "1-0-1",
        "1%0D%0A",
        "%D9%A1-%D9%A0",
        "%ED%A0%80",
        "9" * 5000 + "-0",
    ],
)
def test_malformed_or_huge_line_ids_are_line_not_found(api_multi, line_id):
    url = f"/api/v1/searches/{api_multi.task_id}/lines/{line_id}"
    with client_for_project(api_multi.root) as client:
        response = client.get(url)
    payload = assert_error(response, 404, "line_not_found")
    assert set(payload) == {"code", "message", "hint"}
    assert payload["hint"] == "List the lines of the task and use one of their ids."
