from contextlib import contextmanager
import json
from pathlib import Path
import sys

from fastapi.testclient import TestClient

from strategy_lab.api.app import create_app

JOBS_TESTS = Path(__file__).resolve().parents[1] / "jobs"
if str(JOBS_TESTS) not in sys.path:
    sys.path.insert(0, str(JOBS_TESTS))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from results_reference import reference_page

JSON_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}
NONE = type(None)
WINDOW_FIELDS = {
    "start": (str,),
    "end": (str,),
    "close": (str,),
}
LINE_FIELDS = {
    "id": (str,),
    "family_id": (str, NONE),
    "round": (int,),
    "round_key": (str,),
    "timeframe": (str,),
    "direction": (str,),
    "stop_type": (str,),
    "target_type": (str,),
    "exit_mode": (str,),
    "parameters": (dict,),
    "stop": (int, float),
    "target": (int, float),
    "window": (dict,),
    "weekdays": (list,),
    "trades": (int,),
    "net": (int, float),
    "drawdown": (int, float),
    "best_fr": (int, float),
    "median_fr": (int, float),
    "members": (int,),
    "good_marker": (bool,),
    "to_scan": (bool,),
    "reason": (str, NONE),
}
LINES_FIELDS = {
    "task_id": (int,),
    "strategy": (str,),
    "instrument": (str,),
    "rounds_finished": (int,),
    "rounds_total": (int, NONE),
    "total_lines": (int,),
    "page": (int,),
    "page_size": (int,),
    "total_pages": (int,),
    "lines": (list,),
}
OPENED_FIELDS = {
    "line": (dict,),
    "check": (dict,),
    "trades": (list,),
    "equity": (list,),
}
CHECK_FIELDS = {
    "result": (str,),
    "code_changed": (bool,),
    "stored": (dict,),
    "recomputed": (dict,),
}
CHECK_NUMBERS_FIELDS = {
    "trades": (int,),
    "net": (int, float),
    "drawdown": (int, float),
    "best_fr": (int, float),
}
TRADE_FIELDS = {
    "number": (int,),
    "side": (str,),
    "entry_time": (str,),
    "exit_time": (str,),
    "entry_price": (int, float),
    "exit_price": (int, float),
    "stop_price": (int, float, NONE),
    "target_price": (int, float, NONE),
    "exit_reason": (str,),
    "ambiguous": (bool,),
    "gross": (int, float),
    "costs": (int, float),
    "net": (int, float),
    "mae": (int, float),
    "mfe": (int, float),
}
EQUITY_FIELDS = {
    "time": (str,),
    "net_total": (int, float),
    "drawdown": (int, float),
}


class IdleWorker:
    pid = 0

    def is_alive(self):
        return True

    def exit_result(self):
        return None

    def stop(self):
        pass


def idle_opener(root):
    return IdleWorker()


@contextmanager
def client_for_project(root):
    app = create_app(root, worker_opener=idle_opener)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client


def assert_types(payload, spec):
    assert set(payload) == set(spec)
    for name, allowed in spec.items():
        assert type(payload[name]) in allowed, (name, payload[name])


def assert_line_item(item):
    assert_types(item, LINE_FIELDS)
    assert_types(item["window"], WINDOW_FIELDS)
    assert all(type(value) in (int, float) for value in item["parameters"].values())
    assert all(type(day) is str for day in item["weekdays"])
    if item["stop_type"] == "points":
        assert type(item["stop"]) is int
    else:
        assert type(item["stop"]) is float


def assert_lines_response(payload):
    assert_types(payload, LINES_FIELDS)
    for item in payload["lines"]:
        assert_line_item(item)


def assert_opened_response(payload):
    assert_types(payload, OPENED_FIELDS)
    assert_line_item(payload["line"])
    assert_types(payload["check"], CHECK_FIELDS)
    assert payload["check"]["result"] in {"equal", "different"}
    assert_types(payload["check"]["stored"], CHECK_NUMBERS_FIELDS)
    assert_types(payload["check"]["recomputed"], CHECK_NUMBERS_FIELDS)
    for trade in payload["trades"]:
        assert_types(trade, TRADE_FIELDS)
        assert trade["side"] in {"long", "short"}
        assert trade["exit_reason"] in {"stop", "target", "signal", "close_time"}
    for point in payload["equity"]:
        assert_types(point, EQUITY_FIELDS)


def assert_error(response, status, code):
    assert response.status_code == status
    payload = response.json()
    assert type(payload["code"]) is str and payload["code"] == code
    assert type(payload["message"]) is str and payload["message"]
    assert type(payload["hint"]) is str and payload["hint"]
    assert "detail" not in payload
    return payload


def run_cli(capsys, argv, root):
    from strategy_lab.cli.main import main

    code = main(argv, root)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""
    return json.loads(captured.out)


def filter_options(query):
    options = {}
    if "round" in query:
        options["round_number"] = int(query["round"])
    if "timeframe" in query:
        options["timeframes"] = query["timeframe"].split(",")
    if "direction" in query:
        options["direction"] = query["direction"]
    if "weekdays" in query:
        options["weekdays"] = query["weekdays"].split(",")
    if "start_from" in query:
        options["start_from"] = query["start_from"]
    if "end_until" in query:
        options["end_until"] = query["end_until"]
    if "min_fr" in query:
        options["min_fr"] = float(query["min_fr"])
    if "min_trades" in query:
        options["min_trades"] = int(query["min_trades"])
    if "min_net" in query:
        options["min_net"] = float(query["min_net"])
    if "sweep" in query:
        options["sweep"] = True if query["sweep"] == "true" else None
    return options
