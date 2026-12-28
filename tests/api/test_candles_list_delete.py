from datetime import datetime

from candles_support import (
    BETA_SHEET,
    CANDLE_ITEM_FIELDS,
    CANDLES_FIELDS,
    CLIENT_HEADERS,
    DELETE_FIELDS,
    add_sheet,
    assert_error,
    assert_error_object,
    assert_types,
    client_for_project,
    files_snapshot,
    import_now,
    make_project,
    row,
    write_pin_source,
    write_rows,
    write_two_months,
)

from strategy_lab.storage.candles.catalog import list_entries
from strategy_lab.storage.candles.pins import pin_task_candles
from strategy_lab.storage.queue.tasks import create_task, delete_task


def test_list_candles_fields_types_and_no_side_effects(tmp_path):
    root = make_project(tmp_path)
    before = files_snapshot(root)
    with client_for_project(root) as client:
        response = client.get("/api/v1/candles")
    assert response.status_code == 200
    payload = response.json()
    assert_types(payload, CANDLES_FIELDS)
    assert [item["instrument"] for item in payload["instruments"]] == ["alpha"]
    item = payload["instruments"][0]
    assert_types(item, CANDLE_ITEM_FIELDS)
    assert item == {
        "instrument": "alpha",
        "count": 0,
        "first_candle": None,
        "last_candle": None,
        "holdout_months": 6,
        "cut": None,
        "error": None,
    }
    assert not (root / "data").exists()
    assert files_snapshot(root) == before


def test_list_candles_after_import_and_one_damaged_instrument(tmp_path):
    root = make_project(tmp_path)
    add_sheet(root, "beta", BETA_SHEET)
    (root / "configs" / "defaults" / "instruments" / "gamma.json").write_text(
        "{", encoding="utf-8"
    )
    write_rows(
        root,
        "ALPHA_P",
        [row(datetime(2024, 1, 10, 9, 0), volume=1)],
    )
    write_rows(
        root,
        "BETA_P",
        [
            row(datetime(2023, 6, 1, 9, 0), symbol="BETA$P", volume=1),
            row(datetime(2024, 2, 15, 10, 10), symbol="BETA$P", volume=2),
        ],
    )
    with client_for_project(root) as client:
        assert import_now(client, "alpha")["state"] == "done"
        assert import_now(client, "beta")["state"] == "done"
        (root / "data/candles/beta/2024-02/v1.parquet").write_bytes(b"damaged")
        response = client.get("/api/v1/candles")
    assert response.status_code == 200
    payload = response.json()
    assert_types(payload, CANDLES_FIELDS)
    assert [item["instrument"] for item in payload["instruments"]] == [
        "alpha",
        "beta",
        "gamma",
    ]
    alpha, beta, gamma = payload["instruments"]
    assert_types(alpha, CANDLE_ITEM_FIELDS)
    assert alpha == {
        "instrument": "alpha",
        "count": 1,
        "first_candle": "2024-01-10T09:00:00",
        "last_candle": "2024-01-10T09:00:00",
        "holdout_months": 6,
        "cut": None,
        "error": {
            "code": "holdout_unavailable",
            "message": alpha["error"]["message"],
            "hint": alpha["error"]["hint"],
        },
    }
    assert_error_object(alpha["error"], "holdout_unavailable")
    assert_types(beta, CANDLE_ITEM_FIELDS)
    assert beta == {
        "instrument": "beta",
        "count": 2,
        "first_candle": "2023-06-01T09:00:00",
        "last_candle": "2024-02-15T10:10:00",
        "holdout_months": 6,
        "cut": "2023-08-15T00:00:00",
        "error": None,
    }
    assert_types(gamma, CANDLE_ITEM_FIELDS)
    assert gamma["instrument"] == "gamma"
    assert gamma["count"] == 0
    assert gamma["first_candle"] is None
    assert gamma["last_candle"] is None
    assert gamma["holdout_months"] is None
    assert gamma["cut"] is None
    assert_error_object(gamma["error"], "config_invalid_json")


def test_delete_candles_fields_types_and_errors(tmp_path):
    root = make_project(tmp_path)
    write_two_months(root)
    with client_for_project(root) as client:
        assert import_now(client)["state"] == "done"
        response = client.delete("/api/v1/candles/alpha", headers=CLIENT_HEADERS)
        assert response.status_code == 200, response.text
        payload = response.json()
        assert_types(payload, DELETE_FIELDS)
        assert payload == {
            "instrument": "alpha",
            "deleted_candles": 3,
            "deleted_months": 2,
        }
        assert not (root / "data/candles/alpha").exists()
        missing = client.delete("/api/v1/candles/alpha", headers=CLIENT_HEADERS)
        assert_error(missing, 404, "candles_not_found")
        unauthorized = client.delete("/api/v1/candles/alpha")
        assert_error(unauthorized, 403, "origin_refused")
    fresh = make_project(tmp_path, name="fresh")
    with client_for_project(fresh) as client:
        response = client.delete("/api/v1/candles/alpha", headers=CLIENT_HEADERS)
        assert_error(response, 404, "candles_not_found")
        for name in ("Bad", "%C3%A9"):
            response = client.delete(f"/api/v1/candles/{name}", headers=CLIENT_HEADERS)
            assert_error(response, 404, "instrument_not_found")
    assert not (fresh / "data").exists()


def test_delete_candles_refused_when_pinned_and_accepted_after_task_deleted(
    tmp_path,
):
    root = make_project(tmp_path)
    write_pin_source(root)
    with client_for_project(root) as client:
        done = import_now(client)
        assert done["state"] == "done"
        data_path = root / "data"
        task = create_task(data_path, "search", "channel_breakout", "alpha")
        pin_task_candles(data_path, task.id, 6)
        refusal = client.delete("/api/v1/candles/alpha", headers=CLIENT_HEADERS)
        payload = assert_error(refusal, 409, "candles_in_use")
        assert str(task.id) in payload["message"]
        assert list_entries(data_path, "alpha")
        assert delete_task(data_path, task.id) is True
        response = client.delete("/api/v1/candles/alpha", headers=CLIENT_HEADERS)
        assert response.status_code == 200, response.text
        assert response.json() == {
            "instrument": "alpha",
            "deleted_candles": 2,
            "deleted_months": 2,
        }
