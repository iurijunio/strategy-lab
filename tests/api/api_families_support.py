from api_results_support import (
    NONE,
    assert_line_item,
    assert_lines_response,
    assert_types,
    client_for_project,
    filter_options,
    reference_page,
    run_cli,
)

RANGE_FIELDS = {"min": (int, float), "max": (int, float)}
WINDOW_FIELDS = {"start": (str,), "end": (str,), "close": (str,)}
FAMILY_FIELDS = {
    "id": (str,),
    "timeframe": (str,),
    "rounds": (list,),
    "directions": (list,),
    "stop_types": (list,),
    "target_types": (list,),
    "exit_modes": (list,),
    "lines": (int,),
    "best_fr": (int, float),
    "median_fr": (int, float),
    "ranges_to_test": (dict,),
    "windows": (list,),
    "weekday_groups": (list,),
    "cover_line": (dict,),
}
FAMILIES_FIELDS = {
    "task_id": (int,),
    "strategy": (str,),
    "instrument": (str,),
    "rounds_finished": (int,),
    "rounds_total": (int, NONE),
    "total_families": (int,),
    "page": (int,),
    "page_size": (int,),
    "total_pages": (int,),
    "families": (list,),
}
REDO_FIELDS = {"id": (int,), "families": (list,), "worker": (dict,)}
REDO_FAMILY_FIELDS = {
    "timeframe": (str,),
    "state": (str,),
    "count": (int, NONE),
    "min_equal_trades": (int, float, NONE),
    "failure_code": (str, NONE),
    "failure_message": (str, NONE),
}
WORKER_FIELDS = {
    "state": (str,),
    "started_at": (str, NONE),
    "last_error": (dict, NONE),
}
FAMILIES_PAGE = "/api/v1/searches/{}/families"
FAMILY_LINES_PAGE = "/api/v1/searches/{}/families/{}/lines"


def assert_family_item(item):
    assert_types(item, FAMILY_FIELDS)
    for window in item["windows"]:
        assert_types(window, WINDOW_FIELDS)
    ranges = item["ranges_to_test"]
    assert set(ranges) == {"parameters", "stop", "target"}
    assert set(ranges["stop"]) == set(item["stop_types"])
    for value in ranges["parameters"].values():
        assert_types(value, RANGE_FIELDS)
    for value in ranges["stop"].values():
        assert_types(value, RANGE_FIELDS)
    assert_types(ranges["target"], RANGE_FIELDS)
    assert all(type(day) is str for day in item["stop_types"])
    for group in item["weekday_groups"]:
        assert type(group) is list and all(type(day) is str for day in group)
    assert_line_item(item["cover_line"])


def assert_families_response(payload):
    assert_types(payload, FAMILIES_FIELDS)
    for item in payload["families"]:
        assert_family_item(item)


def assert_redo_response(payload):
    assert_types(payload, REDO_FIELDS)
    for item in payload["families"]:
        assert_types(item, REDO_FAMILY_FIELDS)
    assert_types(payload["worker"], WORKER_FIELDS)
    assert payload["worker"]["state"] in {"stopped", "starting", "running"}


__all__ = [
    "FAMILIES_FIELDS",
    "FAMILIES_PAGE",
    "FAMILY_FIELDS",
    "FAMILY_LINES_PAGE",
    "REDO_FAMILY_FIELDS",
    "REDO_FIELDS",
    "RANGE_FIELDS",
    "WINDOW_FIELDS",
    "WORKER_FIELDS",
    "assert_families_response",
    "assert_family_item",
    "assert_lines_response",
    "assert_redo_response",
    "assert_types",
    "client_for_project",
    "filter_options",
    "reference_page",
    "run_cli",
]
