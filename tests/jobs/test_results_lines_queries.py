import pytest
from results_reference import query_items, reference_page

from strategy_lab.jobs.manage.results import search_lines, search_results

FILTER_CASES = [
    ("round", {"round": "3"}, {"round_number": 3}),
    ("timeframe", {"timeframe": "M15"}, {"timeframes": ["M15"]}),
    ("timeframes_many", {"timeframe": "M5,M15"}, {"timeframes": ["M5", "M15"]}),
    ("direction_both", {"direction": "both"}, {"direction": "both"}),
    ("direction_long", {"direction": "long"}, {"direction": "long"}),
    ("weekdays", {"weekdays": "tue,wed"}, {"weekdays": ["tue", "wed"]}),
    ("start_from", {"start_from": "09:30"}, {"start_from": "09:30"}),
    ("end_until", {"end_until": "10:00"}, {"end_until": "10:00"}),
    ("min_fr", {"min_fr": "500"}, {"min_fr": 500.0}),
    ("min_trades", {"min_trades": "6"}, {"min_trades": 6}),
    ("min_net", {"min_net": "500"}, {"min_net": 500.0}),
    ("sweep_true", {"sweep": "true"}, {"sweep": True}),
    ("sweep_false", {"sweep": "false"}, {"sweep": None}),
]
COMBO_CASES = [
    (
        "all",
        {
            "timeframe": "M5,M15",
            "direction": "both",
            "weekdays": "mon,tue",
            "start_from": "09:00",
            "end_until": "10:30",
            "min_fr": "100",
            "min_trades": "2",
            "min_net": "100",
            "sweep": "true",
            "sort": "net",
            "order": "asc",
        },
        {
            "timeframes": ["M5", "M15"],
            "direction": "both",
            "weekdays": ["mon", "tue"],
            "start_from": "09:00",
            "end_until": "10:30",
            "min_fr": 100.0,
            "min_trades": 2,
            "min_net": 100.0,
            "sweep": True,
        },
        "net",
        "asc",
    ),
    (
        "round_and_window",
        {
            "round": "8",
            "timeframe": "M15",
            "direction": "both",
            "weekdays": "mon,tue",
            "start_from": "09:30",
            "end_until": "10:00",
            "min_trades": "3",
            "sweep": "true",
        },
        {
            "round_number": 8,
            "timeframes": ["M15"],
            "direction": "both",
            "weekdays": ["mon", "tue"],
            "start_from": "09:30",
            "end_until": "10:00",
            "min_trades": 3,
            "sweep": True,
        },
        "median_fr",
        "desc",
    ),
    (
        "window_and_sort",
        {
            "timeframe": "M5,M15",
            "direction": "long",
            "start_from": "09:30",
            "end_until": "10:00",
            "min_fr": "100",
            "min_net": "100",
            "sort": "stop_type",
            "order": "desc",
        },
        {
            "timeframes": ["M5", "M15"],
            "direction": "long",
            "start_from": "09:30",
            "end_until": "10:00",
            "min_fr": 100.0,
            "min_net": 100.0,
        },
        "stop_type",
        "desc",
    ),
    (
        "values_and_param_sort",
        {
            "min_fr": "300",
            "min_trades": "4",
            "min_net": "300",
            "sort": "parameters.channel_period",
            "order": "asc",
        },
        {"min_fr": 300.0, "min_trades": 4, "min_net": 300.0},
        "parameters.channel_period",
        "asc",
    ),
    (
        "weekdays_and_sweep",
        {
            "weekdays": "mon,tue,wed",
            "direction": "both",
            "sweep": "true",
            "sort": "weekdays",
            "order": "desc",
        },
        {"weekdays": ["mon", "tue", "wed"], "direction": "both", "sweep": True},
        "weekdays",
        "desc",
    ),
]
LINE_KEYS = {
    "id",
    "family_id",
    "round",
    "round_key",
    "timeframe",
    "direction",
    "stop_type",
    "target_type",
    "exit_mode",
    "parameters",
    "stop",
    "target",
    "window",
    "weekdays",
    "trades",
    "net",
    "drawdown",
    "best_fr",
    "median_fr",
    "members",
    "good_marker",
    "to_scan",
    "reason",
}


def compare_page(project, options, query, sort="median_fr", order="desc"):
    payload = search_lines(
        project.root,
        project.task_id,
        params=query_items(page="1", page_size="200", **query),
    )
    expected, total, pages = reference_page(
        project.lines,
        options,
        sort=sort,
        order=order,
        page=1,
        page_size=200,
    )
    assert payload["total_lines"] == total
    assert payload["total_pages"] == pages
    assert payload["page"] == 1
    assert payload["page_size"] == 200
    assert payload["lines"] == expected
    return payload


@pytest.mark.parametrize(
    ("query", "options"),
    [case[1:] for case in FILTER_CASES],
    ids=[case[0] for case in FILTER_CASES],
)
def test_every_filter_alone_matches_plain_python(multi_results, query, options):
    if query.get("sweep") == "true":
        assert (
            0
            < reference_page(multi_results.lines, options)[1]
            < len(multi_results.lines)
        )
    compare_page(multi_results, options, query)


@pytest.mark.parametrize(
    ("query", "options", "sort", "order"),
    [case[1:] for case in COMBO_CASES],
    ids=[case[0] for case in COMBO_CASES],
)
def test_filter_combinations_match_plain_python(
    multi_results, query, options, sort, order
):
    compare_page(multi_results, options, query, sort=sort, order=order)


def test_empty_filter_result_has_zero_pages(multi_results):
    payload = search_lines(
        multi_results.root,
        multi_results.task_id,
        params=query_items(min_net="999999999"),
    )
    assert payload["total_lines"] == 0
    assert payload["total_pages"] == 0
    assert payload["lines"] == []
    assert payload["page"] == 1
    assert payload["page_size"] == 20


def test_line_fields_and_fixed_ids(multi_results):
    payload = search_lines(
        multi_results.root,
        multi_results.task_id,
        params=query_items(page="1", page_size="200"),
    )
    assert payload["lines"]
    expected_by_id = {item["id"]: item for item in multi_results.lines}
    for line in payload["lines"]:
        assert set(line) == LINE_KEYS
        assert line["family_id"] == expected_by_id[line["id"]]["family_id"]
        assert line["id"] == f"{line['round']}-{line['id'].split('-')[1]}"
        assert line["id"].split("-")[1] == str(int(line["id"].split("-")[1]))
        assert line["round_key"].split(":") == [
            line["timeframe"],
            line["direction"],
            line["stop_type"],
            line["target_type"],
            line["exit_mode"],
        ]


def test_cli_search_results_allows_pages_above_200(multi_results):
    payload = search_results(multi_results.root, multi_results.task_id, page_size=500)
    assert payload["page_size"] == 500
    assert len(payload["lines"]) == len(multi_results.lines)
    assert (
        payload["lines"]
        == reference_page(multi_results.lines, {}, page=1, page_size=500)[0]
    )
