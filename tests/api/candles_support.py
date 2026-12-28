import json
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import duckdb
from fastapi.testclient import TestClient

from strategy_lab.api.app import create_app

WRITE_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}
CLIENT_HEADERS = {"X-Slab-Client": "1"}
NONE = type(None)

SHEET = {
    "source_folder": "ALPHA_P",
    "source_symbol": "ALPHA$P",
    "price_scale": 100,
    "tick_size": 0.25,
    "point_value": 2.5,
    "currency": "USD",
    "timezone": "UTC",
    "clock_offset_minutes": -180,
    "brokerage": 0.1,
    "fees": 0.05,
    "slippage_ticks": 1,
    "holdout_months": 6,
}
BETA_SHEET = {**SHEET, "source_folder": "BETA_P", "source_symbol": "BETA$P"}
DEFINITIONS = (
    "symbol VARCHAR, ts TIMESTAMP, open BIGINT, high BIGINT, low BIGINT, "
    "close BIGINT, volume BIGINT"
)
COLUMNS = [
    ("symbol", "VARCHAR"),
    ("ts", "TIMESTAMP"),
    ("open", "BIGINT"),
    ("high", "BIGINT"),
    ("low", "BIGINT"),
    ("close", "BIGINT"),
    ("volume", "BIGINT"),
]

CANDLE_ITEM_FIELDS = {
    "instrument": (str,),
    "count": (int,),
    "first_candle": (str, NONE),
    "last_candle": (str, NONE),
    "holdout_months": (int, NONE),
    "cut": (str, NONE),
    "error": (dict, NONE),
}
CANDLES_FIELDS = {"instruments": (list,)}
DELETE_FIELDS = {
    "instrument": (str,),
    "deleted_candles": (int,),
    "deleted_months": (int,),
}
OPERATION_FIELDS = {
    "id": (str,),
    "type": (str,),
    "instrument": (str,),
    "state": (str,),
    "result": (dict, NONE),
    "error": (dict, NONE),
}
IMPORT_RESULT_FIELDS = {
    "added": (int,),
    "corrected": (int,),
    "months_written": (list,),
    "total": (int,),
    "first_candle": (str, NONE),
    "last_candle": (str, NONE),
}
VERIFY_RESULT_FIELDS = {
    "count": (int,),
    "months": (int,),
    "first_candle": (str,),
    "last_candle": (str,),
    "signature": (str,),
}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def make_project(tmp_path, name="project"):
    root = tmp_path / name
    defaults = root / "configs" / "defaults"
    write_json(
        defaults / "device.json",
        {
            "max_parallel_jobs": 1,
            "max_memory_mb": 1024,
            "data_path": "data",
            "cores": 1,
            "signal_cache_mb": 128,
        },
    )
    write_json(defaults / "import.json", {"source_path": "data/source"})
    add_sheet(root, "alpha", SHEET)
    return root


def add_sheet(root, name, sheet):
    return write_json(
        Path(root) / "configs" / "defaults" / "instruments" / f"{name}.json",
        sheet,
    )


def add_user_sheet(root, name, sheet):
    return write_json(
        Path(root) / "configs" / "instruments" / f"{name}.json",
        sheet,
    )


def row(
    ts,
    symbol="ALPHA$P",
    volume=1,
    open_=10000,
    high=10025,
    low=9975,
    close=10000,
):
    return (symbol, ts, open_, high, low, close, volume)


def write_rows(root, folder, rows):
    grouped = {}
    for item in rows:
        grouped.setdefault(item[1].year, []).append(item)
    base = Path(root) / "data" / "source" / folder
    for year, items in sorted(grouped.items()):
        path = base / f"year={year}" / "data.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.unlink()
        columns = [
            (name, sql_type, [item[index] for item in items])
            for index, (name, sql_type) in enumerate(COLUMNS)
        ]
        definitions = ", ".join(f'"{name}" {sql_type}' for name, sql_type, _ in columns)
        values = zip(*(data for _, _, data in columns))
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            connection = duckdb.connect(":memory:", config={"temp_directory": temp})
            try:
                connection.execute(f"CREATE TABLE data ({definitions})")
                with connection.appender("data") as appender:
                    for item in values:
                        appender.append_row(*item)
                connection.sql("SELECT * FROM data").write_parquet(
                    str(path), compression="zstd"
                )
            finally:
                connection.close()
    return base


def write_two_months(root, folder="ALPHA_P", symbol="ALPHA$P"):
    from datetime import datetime

    return write_rows(
        root,
        folder,
        [
            row(datetime(2024, 1, 10, 9, 0), symbol=symbol, volume=1),
            row(datetime(2024, 1, 10, 9, 1), symbol=symbol, volume=2),
            row(datetime(2024, 2, 15, 10, 10), symbol=symbol, volume=3),
        ],
    )


def write_pin_source(root, folder="ALPHA_P", symbol="ALPHA$P"):
    from datetime import datetime

    return write_rows(
        root,
        folder,
        [
            row(datetime(2023, 6, 1, 9, 0), symbol=symbol, volume=1),
            row(datetime(2024, 2, 15, 10, 10), symbol=symbol, volume=2),
        ],
    )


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


def files_snapshot(root, *, ignore=(".device.lock", "import.lock")):
    result = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file() and path.name not in ignore:
            result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result


def post_import(client, instrument="alpha", body=None):
    return client.post(
        f"/api/v1/candles/{instrument}/import",
        json={} if body is None else body,
        headers=WRITE_HEADERS,
    )


def post_verify(client, instrument="alpha"):
    return client.post(
        f"/api/v1/candles/{instrument}/verify",
        json={},
        headers=WRITE_HEADERS,
    )


def wait_operation(client, operation_id, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/operations/{operation_id}")
        assert response.status_code == 200, response.text
        payload = response.json()
        if payload["state"] != "running":
            return payload
        time.sleep(0.01)
    raise AssertionError(f"Operation {operation_id} stayed running.")


def import_now(client, instrument="alpha", body=None):
    response = post_import(client, instrument, body)
    assert response.status_code == 202, response.text
    return wait_operation(client, response.json()["id"])


def verify_now(client, instrument="alpha"):
    response = post_verify(client, instrument)
    assert response.status_code == 202, response.text
    return wait_operation(client, response.json()["id"])


def assert_types(payload, spec):
    assert set(payload) == set(spec)
    for name, allowed in spec.items():
        assert type(payload[name]) in allowed, (name, payload[name])


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    payload = response.json()
    assert payload["code"] == code
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    return payload


def assert_error_object(payload, code):
    assert isinstance(payload, dict)
    assert payload["code"] == code
    assert payload["message"] and payload["hint"]
    return payload
