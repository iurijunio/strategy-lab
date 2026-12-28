import json
from datetime import datetime

from files_support import (
    DELETE_HEADERS,
    assert_error,
    row,
    upload,
    write_parquet,
)
from instruments_support import SHEET, post_instrument

from strategy_lab import uploads
from strategy_lab.errors import SlabError


def wdo_rows():
    return [row(datetime(2026, 12, 18, 9, 0), symbol="WDO$N", volume=4)]


def test_delete_instrument_removes_uploaded_files_and_repeats_after_stop(
    client, project, monkeypatch
):
    assert post_instrument(client).status_code == 201
    assert upload(client, "data", wdo_rows(), instrument="wdo").status_code == 201
    folder = project / "data" / "source" / "WDO_N"
    part = folder / "year=2026" / "upload-data.parquet"
    sheet = project / "configs" / "instruments" / "wdo.json"
    strategy = project / "configs" / "strategies" / "channel_breakout.json"
    assert part.is_file()

    original = uploads.delete_instrument_uploads

    def fail(*args, **kwargs):
        raise SlabError("internal_error", "stopped", "retry")

    monkeypatch.setattr(uploads, "delete_instrument_uploads", fail)
    stopped = client.delete("/api/v1/instruments/wdo", headers=DELETE_HEADERS)
    assert_error(stopped, 500, "internal_error")
    assert sheet.is_file()
    assert not strategy.exists()
    assert part.is_file()

    monkeypatch.setattr(uploads, "delete_instrument_uploads", original)
    finished = client.delete("/api/v1/instruments/wdo", headers=DELETE_HEADERS)
    assert finished.status_code == 200, finished.text
    assert finished.json()["sheet_deleted"] is True
    assert not folder.exists()
    assert not sheet.exists()


def test_delete_instrument_removes_only_its_import_day(client, project):
    assert post_instrument(client).status_code == 201
    days = project / "data" / "import_days"
    days.mkdir(parents=True)
    (days / "wdo.txt").write_text("2026-12-28\n", encoding="utf-8")
    (days / "win.txt").write_text("2026-12-28\n", encoding="utf-8")
    deleted = client.delete("/api/v1/instruments/wdo", headers=DELETE_HEADERS)
    assert deleted.status_code == 200, deleted.text
    assert [path.name for path in days.iterdir()] == ["win.txt"]

    (days / "win.txt").unlink()
    assert post_instrument(client).status_code == 201
    (days / "wdo.txt").write_text("2026-12-28\n", encoding="utf-8")
    deleted = client.delete("/api/v1/instruments/wdo", headers=DELETE_HEADERS)
    assert deleted.status_code == 200, deleted.text
    assert not days.exists()


def test_delete_instrument_keeps_hand_placed_files(client, project):
    assert post_instrument(client).status_code == 201
    assert upload(client, "data", wdo_rows(), instrument="wdo").status_code == 201
    hand = write_parquet(
        project / "data" / "source" / "WDO_N" / "year=2026" / "hand.parquet",
        wdo_rows(),
    )
    before = hand.read_bytes()
    deleted = client.delete("/api/v1/instruments/wdo", headers=DELETE_HEADERS)
    assert deleted.status_code == 200, deleted.text
    assert hand.read_bytes() == before
    uploaded = (
        project / "data" / "source" / "WDO_N" / "year=2026" / "upload-data.parquet"
    )
    assert not uploaded.exists()


def test_delete_instrument_leaves_files_when_another_sheet_uses_the_source_folder(
    client, project
):
    assert post_instrument(client).status_code == 201
    second = dict(SHEET, source_folder="WDQ_N", source_symbol="WDQ$N")
    assert post_instrument(client, name="wdq", sheet=second).status_code == 201
    assert upload(client, "data", wdo_rows(), instrument="wdo").status_code == 201
    part = project / "data" / "source" / "WDO_N" / "year=2026" / "upload-data.parquet"
    assert part.is_file()
    wdq_sheet = project / "configs" / "instruments" / "wdq.json"
    data = json.loads(wdq_sheet.read_text(encoding="utf-8"))
    data["source_folder"] = "WDO_N"
    wdq_sheet.write_text(json.dumps(data), encoding="utf-8")
    deleted = client.delete("/api/v1/instruments/wdo", headers=DELETE_HEADERS)
    assert deleted.status_code == 200, deleted.text
    assert part.is_file()


def test_delete_instrument_leaves_files_when_another_sheet_cannot_be_read(
    client, project
):
    assert post_instrument(client).status_code == 201
    second = dict(SHEET, source_folder="WDQ_N", source_symbol="WDQ$N")
    assert post_instrument(client, name="wdq", sheet=second).status_code == 201
    assert upload(client, "data", wdo_rows(), instrument="wdo").status_code == 201
    part = project / "data" / "source" / "WDO_N" / "year=2026" / "upload-data.parquet"
    wdq_sheet = project / "configs" / "instruments" / "wdq.json"
    wdq_sheet.write_text('{"source_folder": "WDO_N"', encoding="utf-8")
    deleted = client.delete("/api/v1/instruments/wdo", headers=DELETE_HEADERS)
    assert deleted.status_code == 200, deleted.text
    assert part.is_file()
