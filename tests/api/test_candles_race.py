import threading
from datetime import datetime

from candles_support import (
    CLIENT_HEADERS,
    SHEET,
    add_user_sheet,
    assert_error,
    client_for_project,
    import_now,
    make_project,
    post_import,
    row,
    wait_operation,
    write_rows,
    write_two_months,
)

import strategy_lab.instruments as instrument_ops
from strategy_lab.storage.candles.catalog import list_entries

WDO_SHEET = {
    **SHEET,
    "source_folder": "WDO_N",
    "source_symbol": "WDO$N",
}


def run_delete(root, result):
    try:
        result["deleted"] = instrument_ops.delete_instrument(root, "wdo")
    except Exception as exc:
        result["error"] = exc


def test_import_holds_lock_so_delete_instrument_is_refused(tmp_path, monkeypatch):
    import strategy_lab.candles as candles_module

    root = make_project(tmp_path)
    add_user_sheet(root, "wdo", WDO_SHEET)
    write_two_months(root, folder="WDO_N", symbol="WDO$N")
    with client_for_project(root) as client:
        first = import_now(client, "wdo")
        assert first["state"] == "done"
        write_rows(
            root,
            "WDO_N",
            [
                row(datetime(2024, 1, 10, 9, 0), symbol="WDO$N", volume=1),
                row(datetime(2024, 1, 10, 9, 1), symbol="WDO$N", volume=2),
                row(datetime(2024, 2, 15, 10, 10), symbol="WDO$N", volume=8),
            ],
        )
        entered = threading.Event()
        release = threading.Event()
        original = candles_module.import_candles

        def gated(*args, **kwargs):
            entered.set()
            assert release.wait(10)
            return original(*args, **kwargs)

        monkeypatch.setattr(candles_module, "import_candles", gated)
        response = post_import(client, "wdo")
        assert response.status_code == 202
        assert entered.wait(10)
        delete = client.delete("/api/v1/instruments/wdo", headers=CLIENT_HEADERS)
        assert_error(delete, 409, "import_running")
        assert (root / "configs/instruments/wdo.json").is_file()
        release.set()
        done = wait_operation(client, response.json()["id"])
        assert done["state"] == "done"
        assert done["result"]["corrected"] == 1
        assert (root / "configs/instruments/wdo.json").is_file()
        assert (root / "data/candles/wdo/2024-02/v2.parquet").is_file()


def test_delete_wins_and_import_leaves_no_candles_without_instrument(
    tmp_path, monkeypatch
):
    root = make_project(tmp_path)
    add_user_sheet(root, "wdo", WDO_SHEET)
    write_two_months(root, folder="WDO_N", symbol="WDO$N")
    entered = threading.Event()
    release = threading.Event()
    original_delete_sheet = instrument_ops._delete_sheet

    def gated_delete_sheet(root_arg, name):
        if name == "wdo":
            entered.set()
            assert release.wait(10)
        return original_delete_sheet(root_arg, name)

    monkeypatch.setattr(instrument_ops, "_delete_sheet", gated_delete_sheet)
    result = {}
    delete_thread = threading.Thread(target=run_delete, args=(root, result))
    delete_thread.start()
    try:
        assert entered.wait(10)
        with client_for_project(root) as client:
            response = post_import(client, "wdo")
            assert response.status_code == 202, response.text
            release.set()
            delete_thread.join(10)
            assert not delete_thread.is_alive()
            assert "error" not in result
            assert result["deleted"]["sheet_deleted"] is True
            done = wait_operation(client, response.json()["id"])
        assert done["state"] == "failed"
        assert done["error"]["code"] == "instrument_not_found"
        assert not (root / "configs/instruments/wdo.json").exists()
        assert not (root / "data/candles/wdo").exists()
        if (root / "data/slab.db").is_file():
            assert list_entries(root / "data", "wdo") == []
    finally:
        release.set()
        delete_thread.join(10)
