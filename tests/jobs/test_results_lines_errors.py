import pytest
from job_support import make_project
from starlette.datastructures import QueryParams

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.results import search_lines

ERROR_CASES = [
    ("unknown_query", [("bogus", "1")], "bogus"),
    ("unknown_sort", [("sort", "bogus")], "sort"),
    ("unknown_parameter", [("sort", "parameters.bogus")], "sort"),
    ("empty_parameter", [("sort", "parameters.")], "sort"),
    ("unknown_timeframe", [("timeframe", "M0")], "timeframe"),
    ("unknown_timeframe_text", [("timeframe", "five")], "timeframe"),
    ("unknown_timeframe_range", [("timeframe", "M1441")], "timeframe"),
    ("repeated_timeframe_list", [("timeframe", "M5,M5")], "timeframe"),
    ("empty_timeframe", [("timeframe", "M5,")], "timeframe"),
    ("unknown_weekday", [("weekdays", "funday")], "weekdays"),
    ("repeated_weekday_list", [("weekdays", "mon,mon")], "weekdays"),
    ("empty_weekday", [("weekdays", "mon,")], "weekdays"),
    ("time_short_hour", [("start_from", "9:00")], "start_from"),
    ("time_bad_minute", [("end_until", "10:60")], "end_until"),
    ("time_bad_hour", [("end_until", "25:00")], "end_until"),
    ("time_text", [("start_from", "noon")], "start_from"),
    ("non_finite_fr_nan", [("min_fr", "nan")], "min_fr"),
    ("non_finite_fr_inf", [("min_fr", "inf")], "min_fr"),
    ("non_finite_fr_overflow", [("min_fr", "1e999")], "min_fr"),
    ("non_finite_net", [("min_net", "-inf")], "min_net"),
    ("bad_fr", [("min_fr", "abc")], "min_fr"),
    ("bad_net", [("min_net", "")], "min_net"),
    ("bad_trades_float", [("min_trades", "1.5")], "min_trades"),
    ("bad_trades_text", [("min_trades", "many")], "min_trades"),
    ("bad_direction", [("direction", "up")], "direction"),
    ("bad_order", [("order", "up")], "order"),
    ("bad_sweep", [("sweep", "yes")], "sweep"),
    ("bad_round_zero", [("round", "0")], "round"),
    ("bad_round_text", [("round", "one")], "round"),
    ("bad_page_zero", [("page", "0")], "page"),
    ("bad_page_text", [("page", "x")], "page"),
    ("bad_page_size_zero", [("page_size", "0")], "page_size"),
    ("bad_page_size_high", [("page_size", "201")], "page_size"),
    ("bad_page_size_text", [("page_size", "x")], "page_size"),
    ("repeated_sort", [("sort", "net"), ("sort", "median_fr")], "sort"),
    ("repeated_page", [("page", "1"), ("page", "2")], "page"),
    ("repeated_sweep", [("sweep", "true"), ("sweep", "true")], "sweep"),
    ("repeated_timeframe", [("timeframe", "M5"), ("timeframe", "M15")], "timeframe"),
]


@pytest.mark.parametrize(
    ("items", "field"),
    [case[1:] for case in ERROR_CASES],
    ids=[case[0] for case in ERROR_CASES],
)
def test_invalid_query_options_are_usage_error_with_field(multi_results, items, field):
    with pytest.raises(SlabError) as info:
        search_lines(multi_results.root, multi_results.task_id, params=items)
    assert info.value.code == "usage_error"
    assert info.value.field == field
    assert field in info.value.message
    assert info.value.hint


def test_round_must_be_finished(multi_results):
    with pytest.raises(SlabError) as info:
        search_lines(
            multi_results.root,
            multi_results.task_id,
            params=[("round", "99")],
        )
    assert info.value.code == "round_not_finished"
    assert info.value.details["round"] == 99


def test_repeated_starlette_query_params_are_usage_error(multi_results):
    params = QueryParams("sort=net&sort=median_fr").multi_items()
    with pytest.raises(SlabError) as info:
        search_lines(multi_results.root, multi_results.task_id, params=params)
    assert info.value.code == "usage_error"
    assert info.value.field == "sort"
    assert "sort" in info.value.message


def test_mapping_query_params_are_refused_clearly(multi_results):
    query = QueryParams("sort=net&sort=median_fr")
    with pytest.raises(TypeError, match="iterable of"):
        search_lines(multi_results.root, multi_results.task_id, params=query)
    with pytest.raises(TypeError, match="iterable of"):
        search_lines(
            multi_results.root,
            multi_results.task_id,
            params={"sort": "net"},
        )


def test_query_boundaries_are_accepted(multi_results):
    params = [
        ("round", "8"),
        ("timeframe", "M5,M15"),
        ("direction", "both"),
        ("weekdays", "mon,tue,wed,thu,fri"),
        ("start_from", "00:00"),
        ("end_until", "24:00"),
        ("min_fr", "-1e9"),
        ("min_trades", "-5"),
        ("min_net", "-1.5"),
        ("sweep", "false"),
        ("sort", "parameters.offset_ticks"),
        ("order", "asc"),
        ("page", "1"),
        ("page_size", "200"),
    ]
    payload = search_lines(multi_results.root, multi_results.task_id, params=params)
    assert payload["page_size"] == 200
    assert payload["total_lines"] == len(payload["lines"])
    assert payload["total_pages"] == (1 if payload["total_lines"] else 0)
    assert payload["lines"]
    assert all(line["round"] == 8 for line in payload["lines"])


def test_missing_task_is_task_not_found_after_valid_options(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False, name="fresh")
    with pytest.raises(SlabError) as info:
        search_lines(project.root, 99)
    assert info.value.code == "task_not_found"
    assert not (project.data_path / "slab.db").exists()
