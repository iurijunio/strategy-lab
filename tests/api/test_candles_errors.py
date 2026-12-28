from datetime import datetime, timedelta, timezone

from candles_support import (
    SHEET,
    assert_error_object,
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


def failed_operation(client, action="import", instrument="alpha", code=None):
    if action == "import":
        response = post_import(client, instrument)
    else:
        response = post_verify(client, instrument)
    assert response.status_code == 202, response.text
    done = wait_operation(client, response.json()["id"])
    assert done["state"] == "failed"
    assert done["result"] is None
    assert_error_object(done["error"], code)
    return done


def test_source_not_found(tmp_path):
    root = make_project(tmp_path)
    with client_for_project(root) as client:
        failed_operation(client, code="source_not_found")
    assert not (root / "data/candles").exists()


def test_source_busy(tmp_path):
    root = make_project(tmp_path)
    write_two_months(root)
    (root / "data/source/ALPHA_P.novo").mkdir(parents=True)
    with client_for_project(root) as client:
        failed_operation(client, code="source_busy")


def test_source_invalid(tmp_path):
    root = make_project(tmp_path)
    write_rows(
        root,
        "ALPHA_P",
        [row(datetime(2024, 1, 10, 9, 0), symbol="OTHER", volume=1)],
    )
    with client_for_project(root) as client:
        failed_operation(client, code="source_invalid")


def test_source_missing_candles(tmp_path):
    root = make_project(tmp_path)
    first = row(datetime(2024, 2, 15, 10, 10), volume=1)
    second = row(datetime(2024, 2, 15, 10, 11), volume=2)
    write_rows(root, "ALPHA_P", [first, second])
    with client_for_project(root) as client:
        assert import_now(client)["state"] == "done"
        write_rows(root, "ALPHA_P", [first])
        failed_operation(client, code="source_missing_candles")


def test_device_clock_behind(tmp_path):
    root = make_project(tmp_path)
    stored_day = (datetime.now(timezone.utc) + timedelta(days=5)).date()
    ts = datetime(stored_day.year, stored_day.month, stored_day.day, 12, 0)
    write_rows(root, "ALPHA_P", [row(ts, volume=1)])
    from strategy_lab.importing import import_candles
    from trading_core.instruments.model import Instrument

    data_path = root / "data"
    data_path.mkdir(exist_ok=True)
    import_candles(
        data_path,
        data_path / "source",
        "alpha",
        Instrument(**SHEET),
        now=datetime.now(timezone.utc) + timedelta(days=10),
    )
    with client_for_project(root) as client:
        failed_operation(client, code="device_clock_behind")


def test_verify_failures_candles_not_found_and_corrupted(tmp_path):
    root = make_project(tmp_path)
    with client_for_project(root) as client:
        failed_operation(client, "verify", code="candles_not_found")
        write_two_months(root)
        assert import_now(client)["state"] == "done"
        (root / "data/candles/alpha/2024-01/v1.parquet").write_bytes(b"bad")
        failed_operation(client, "verify", code="candles_corrupted")


def test_import_with_broken_sheet_fails_with_config_invalid_json(tmp_path):
    root = make_project(tmp_path)
    write_two_months(root)
    (root / "configs/defaults/instruments/alpha.json").write_text("{", encoding="utf-8")
    with client_for_project(root) as client:
        failed_operation(client, code="config_invalid_json")
