import math

import pytest
from results_reference import query_items, reference_page

from strategy_lab.jobs.manage.results import search_lines

SORT_COLUMNS = [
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


@pytest.mark.parametrize("sort", SORT_COLUMNS)
@pytest.mark.parametrize("order", ["asc", "desc"])
def test_every_sort_column_walks_pages_matching_plain_python(
    multi_results, sort, order
):
    total = len(multi_results.lines)
    expected, counted, _ = reference_page(
        multi_results.lines,
        {},
        sort=sort,
        order=order,
        page=1,
        page_size=1000,
    )
    assert counted == total
    pages = math.ceil(total / 200)
    collected = []
    for page in range(1, pages + 1):
        payload = search_lines(
            multi_results.root,
            multi_results.task_id,
            params=query_items(
                sort=sort,
                order=order,
                page=str(page),
                page_size="200",
            ),
        )
        start = (page - 1) * 200
        assert payload["lines"] == expected[start : start + 200]
        assert payload["total_lines"] == total
        assert payload["total_pages"] == pages
        collected.extend(payload["lines"])
    assert collected == expected
    beyond = search_lines(
        multi_results.root,
        multi_results.task_id,
        params=query_items(
            sort=sort,
            order=order,
            page=str(pages + 1),
            page_size="200",
        ),
    )
    assert beyond["lines"] == []
    assert beyond["total_lines"] == total
    assert beyond["total_pages"] == pages


def test_huge_page_after_last_returns_empty_lines(multi_results):
    _, total, pages = reference_page(multi_results.lines, {}, page=1, page_size=200)
    huge = 9223372036854775807
    payload = search_lines(
        multi_results.root,
        multi_results.task_id,
        params=query_items(page=str(huge), page_size="200"),
    )
    assert payload["page"] == huge
    assert payload["page_size"] == 200
    assert payload["total_lines"] == total
    assert payload["total_pages"] == pages
    assert payload["lines"] == []


def test_default_page_and_walking_pages_cover_every_line_once(multi_results):
    all_lines = multi_results.lines
    expected_default, total, pages = reference_page(all_lines, {}, page=1, page_size=20)
    first = search_lines(multi_results.root, multi_results.task_id)
    assert set(first) == {
        "task_id",
        "strategy",
        "instrument",
        "rounds_finished",
        "rounds_total",
        "total_lines",
        "page",
        "page_size",
        "total_pages",
        "lines",
    }
    assert first["page"] == 1
    assert first["page_size"] == 20
    assert first["total_lines"] == total
    assert first["total_pages"] == pages
    assert first["lines"] == expected_default
    ordered, _, _ = reference_page(all_lines, {}, page=1, page_size=1000)
    collected = []
    for page in range(1, math.ceil(total / 37) + 1):
        payload = search_lines(
            multi_results.root,
            multi_results.task_id,
            params=query_items(page=str(page), page_size="37"),
        )
        start = (page - 1) * 37
        assert payload["lines"] == ordered[start : start + 37]
        collected.extend(payload["lines"])
    assert [line["id"] for line in collected] == [line["id"] for line in ordered]
    assert len(set(line["id"] for line in collected)) == total


def test_filtered_pages_cover_every_filtered_line_once(multi_results):
    options = {"timeframes": ["M15"], "sweep": True}
    ordered, total, _ = reference_page(
        multi_results.lines, options, sort="net", order="asc", page=1, page_size=1000
    )
    collected = []
    for page in range(1, math.ceil(total / 7) + 1):
        payload = search_lines(
            multi_results.root,
            multi_results.task_id,
            params=query_items(
                timeframe="M15",
                sweep="true",
                sort="net",
                order="asc",
                page=str(page),
                page_size="7",
            ),
        )
        start = (page - 1) * 7
        assert payload["lines"] == ordered[start : start + 7]
        assert payload["total_lines"] == total
        assert payload["total_pages"] == math.ceil(total / 7)
        collected.extend(payload["lines"])
    assert [line["id"] for line in collected] == [line["id"] for line in ordered]
    assert len(set(line["id"] for line in collected)) == total
