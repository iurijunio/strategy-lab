import re
from datetime import datetime

from candles_support import (
    CLIENT_HEADERS,
    IMPORT_RESULT_FIELDS,
    OPERATION_FIELDS,
    VERIFY_RESULT_FIELDS,
    WRITE_HEADERS,
    assert_error,
    assert_types,
    client_for_project,
    import_now,
    make_project,
    post_import,
    post_verify,
    row,
    wait_operation,
    write_rows,
    write_two_months,
)

from strategy_lab.storage.candles.reader import read_all_candles_without_cut
from trading_core.candles.signature import signature


def test_import_new_corrected_and_all(tmp_path):
    root = make_project(tmp_path)
    dec = row(datetime(2023, 12, 5, 9, 0), volume=1)
    jan = row(datetime(2024, 1, 10, 9, 0), volume=2)
    feb = row(datetime(2024, 2, 15, 10, 10), volume=3)
    write_rows(root, "ALPHA_P", [dec, jan, feb])
    with client_for_project(root) as client:
        response = post_import(client)
        assert response.status_code == 202, response.text
        started = response.json()
        assert_types(started, OPERATION_FIELDS)
        assert re.fullmatch(r"op-[1-9][0-9]*", started["id"])
        assert started["type"] == "import"
        assert started["instrument"] == "alpha"
        assert started["state"] == "running"
        assert started["result"] is None
        assert started["error"] is None
        done = wait_operation(client, started["id"])
        assert_types(done, OPERATION_FIELDS)
        assert done["state"] == "done"
        assert done["error"] is None
        assert_types(done["result"], IMPORT_RESULT_FIELDS)
        assert done["result"] == {
            "added": 3,
            "corrected": 0,
            "months_written": ["2023-12", "2024-01", "2024-02"],
            "total": 3,
            "first_candle": "2023-12-05T09:00:00",
            "last_candle": "2024-02-15T10:10:00",
        }
        write_rows(
            root,
            "ALPHA_P",
            [
                dec,
                jan,
                row(datetime(2024, 2, 15, 10, 10), volume=7),
            ],
        )
        corrected = import_now(client)
        assert corrected["state"] == "done"
        assert corrected["result"]["added"] == 0
        assert corrected["result"]["corrected"] == 1
        assert corrected["result"]["months_written"] == ["2024-02"]
        assert corrected["result"]["total"] == 3
        write_rows(
            root,
            "ALPHA_P",
            [
                row(datetime(2023, 12, 5, 9, 0), volume=9),
                jan,
                row(datetime(2024, 2, 15, 10, 10), volume=7),
            ],
        )
        normal = import_now(client)
        assert normal["result"]["corrected"] == 0
        assert normal["result"]["months_written"] == []
        response = post_import(client, body={"all": True})
        assert response.status_code == 202, response.text
        full = wait_operation(client, response.json()["id"])
        assert full["state"] == "done"
        assert full["result"]["corrected"] == 1
        assert full["result"]["months_written"] == ["2023-12"]
        stored = read_all_candles_without_cut(root / "data", "alpha")
        assert stored.volume.tolist() == [9, 2, 7]


def test_import_body_rules(tmp_path):
    root = make_project(tmp_path)
    write_two_months(root)
    with client_for_project(root) as client:
        for body in ({"all": "yes"}, {"all": 1}, {"read_all": True}):
            response = post_import(client, body=body)
            assert_error(response, 400, "usage_error")
        response = client.post(
            "/api/v1/candles/alpha/import",
            content=b"",
            headers=WRITE_HEADERS,
        )
        assert response.status_code == 202, response.text
        done = wait_operation(client, response.json()["id"])
        assert done["state"] == "done"
        assert done["result"]["added"] == 3
        missing_header = client.post("/api/v1/candles/alpha/import", json={})
        assert_error(missing_header, 403, "origin_refused")
        no_content_type = client.post(
            "/api/v1/candles/alpha/import",
            content=b"{}",
            headers=CLIENT_HEADERS,
        )
        assert_error(no_content_type, 400, "usage_error")


def test_verify_operation_fields_and_signature(tmp_path):
    root = make_project(tmp_path)
    write_two_months(root)
    with client_for_project(root) as client:
        assert import_now(client)["state"] == "done"
        response = post_verify(client)
        assert response.status_code == 202, response.text
        started = response.json()
        assert_types(started, OPERATION_FIELDS)
        assert started["type"] == "verify"
        assert started["instrument"] == "alpha"
        assert started["state"] == "running"
        done = wait_operation(client, started["id"])
        assert_types(done, OPERATION_FIELDS)
        assert done["state"] == "done"
        assert done["error"] is None
        assert_types(done["result"], VERIFY_RESULT_FIELDS)
        candles = read_all_candles_without_cut(root / "data", "alpha")
        assert done["result"] == {
            "count": 3,
            "months": 2,
            "first_candle": "2024-01-10T09:00:00",
            "last_candle": "2024-02-15T10:10:00",
            "signature": signature(candles),
        }


def test_unknown_instrument_refused_before_creating_operation(tmp_path):
    root = make_project(tmp_path)
    with client_for_project(root) as client:
        for name in ("missing", "Bad", "con"):
            for action in ("import", "verify"):
                response = client.post(
                    f"/api/v1/candles/{name}/{action}",
                    json={},
                    headers=WRITE_HEADERS,
                )
                assert_error(response, 404, "instrument_not_found")
        response = client.get("/api/v1/operations/op-1")
        assert_error(response, 404, "operation_not_found")
        response = client.get("/api/v1/operations/op-2")
        assert_error(response, 404, "operation_not_found")
    assert not (root / "data").exists()
