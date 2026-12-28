from datetime import datetime, timezone

from files_support import (
    DELETE_HEADERS,
    assert_error,
    row,
    source_snapshot,
    upload,
    write_parquet,
)

from strategy_lab.config.load import load_config
from strategy_lab.importing import import_candles
from strategy_lab.storage.candles.catalog import list_entries
from strategy_lab.storage.candles.reader import read_all_candles_without_cut


def test_upload_list_and_delete_fields_and_types(client, project):
    rows = [row(datetime(2026, 12, 18, 9, 0), volume=3)]
    created = upload(client, "data", rows)
    assert created.status_code == 201, created.text
    payload = created.json()
    assert set(payload) == {
        "instrument",
        "file",
        "candles",
        "first_candle",
        "last_candle",
        "size_bytes",
    }
    assert type(payload["instrument"]) is str and payload["instrument"] == "win"
    assert type(payload["file"]) is str and payload["file"] == "data"
    assert type(payload["candles"]) is int and payload["candles"] == 1
    assert payload["first_candle"] == "2026-12-18T09:00:00"
    assert payload["last_candle"] == "2026-12-18T09:00:00"
    assert type(payload["size_bytes"]) is int and payload["size_bytes"] > 0
    part = project / "data" / "source" / "WIN_N" / "year=2026" / "upload-data.parquet"
    assert part.is_file()
    assert payload["size_bytes"] == part.stat().st_size

    listed = client.get("/api/v1/instruments/win/files")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert set(body) == {"instrument", "files"}
    assert body["instrument"] == "win"
    assert len(body["files"]) == 1
    item = body["files"][0]
    assert set(item) == {
        "file",
        "candles",
        "first_candle",
        "last_candle",
        "size_bytes",
        "error",
    }
    assert type(item["file"]) is str
    assert type(item["candles"]) is int
    assert type(item["first_candle"]) is str
    assert type(item["last_candle"]) is str
    assert type(item["size_bytes"]) is int
    assert item["error"] is None
    assert item == {
        "file": "data",
        "candles": 1,
        "first_candle": "2026-12-18T09:00:00",
        "last_candle": "2026-12-18T09:00:00",
        "size_bytes": payload["size_bytes"],
        "error": None,
    }

    deleted = client.delete(
        "/api/v1/instruments/win/files/data", headers=DELETE_HEADERS
    )
    assert deleted.status_code == 200, deleted.text
    answer = deleted.json()
    assert set(answer) == {"instrument", "file", "deleted"}
    assert type(answer["instrument"]) is str
    assert type(answer["file"]) is str
    assert type(answer["deleted"]) is bool
    assert answer == {"instrument": "win", "file": "data", "deleted": True}
    assert not (project / "data" / "source" / "WIN_N").exists()


def test_upload_file_spanning_two_years_is_split_and_listed_together(client, project):
    rows = [
        row(datetime(2025, 12, 31, 23, 59), volume=1),
        row(datetime(2026, 1, 1, 0, 0), volume=2),
    ]
    response = upload(client, "split.parquet", rows)
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["file"] == "split"
    assert payload["candles"] == 2
    assert payload["first_candle"] == "2025-12-31T23:59:00"
    assert payload["last_candle"] == "2026-01-01T00:00:00"
    folder = project / "data" / "source" / "WIN_N"
    first = folder / "year=2025" / "upload-split.parquet"
    second = folder / "year=2026" / "upload-split.parquet"
    assert first.is_file() and second.is_file()
    assert payload["size_bytes"] == first.stat().st_size + second.stat().st_size

    listed = client.get("/api/v1/instruments/win/files").json()["files"]
    assert listed == [
        {
            "file": "split",
            "candles": 2,
            "first_candle": "2025-12-31T23:59:00",
            "last_candle": "2026-01-01T00:00:00",
            "size_bytes": payload["size_bytes"],
            "error": None,
        }
    ]

    deleted = client.delete(
        "/api/v1/instruments/win/files/split", headers=DELETE_HEADERS
    )
    assert deleted.status_code == 200
    assert not first.exists() and not second.exists()
    assert not folder.exists()


def test_hand_placed_file_is_never_listed_changed_or_deleted(client, project):
    folder = project / "data" / "source" / "WIN_N"
    hand = write_parquet(
        folder / "year=2026" / "hand.parquet",
        [row(datetime(2026, 2, 2, 9, 0), volume=5)],
    )
    before = hand.read_bytes()
    response = upload(client, "data", [row(datetime(2025, 12, 31, 9, 0))])
    assert response.status_code == 201, response.text
    assert hand.read_bytes() == before
    listed = client.get("/api/v1/instruments/win/files").json()["files"]
    assert [item["file"] for item in listed] == ["data"]
    deleted = client.delete(
        "/api/v1/instruments/win/files/data", headers=DELETE_HEADERS
    )
    assert deleted.status_code == 200
    assert hand.read_bytes() == before
    assert folder.is_dir()


def test_upload_then_real_import_imports_the_same_minutes(client, project):
    rows = [
        row(datetime(2025, 12, 31, 9, 0), volume=1),
        row(datetime(2026, 1, 2, 10, 0), volume=2),
    ]
    assert upload(client, "data", rows).status_code == 201
    instrument = load_config(project, "instruments/win").model
    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    result = import_candles(
        project / "data",
        project / "data" / "source",
        "win",
        instrument,
        now=now,
    )
    assert result.instrument == "win"
    assert result.added == 2
    assert result.corrected == 0
    assert result.months_written == ("2025-12", "2026-01")
    assert result.total == 2
    stored = read_all_candles_without_cut(project / "data", "win")
    assert [str(value) for value in stored.ts] == [
        "2025-12-31T09:00:00.000000",
        "2026-01-02T10:00:00.000000",
    ]
    assert stored.volume.tolist() == [1, 2]
    assert sorted(entry.month for entry in list_entries(project / "data", "win")) == [
        "2025-12",
        "2026-01",
    ]


def test_delete_keeps_imported_candles_and_repeats_after_partial_delete(
    client, project
):
    rows = [
        row(datetime(2025, 12, 31, 9, 0), volume=1),
        row(datetime(2026, 1, 2, 10, 0), volume=2),
    ]
    assert upload(client, "data", rows).status_code == 201
    instrument = load_config(project, "instruments/win").model
    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    import_candles(
        project / "data", project / "data" / "source", "win", instrument, now=now
    )
    folder = project / "data" / "source" / "WIN_N"
    (folder / "year=2025" / "upload-data.parquet").unlink()
    deleted = client.delete(
        "/api/v1/instruments/win/files/data", headers=DELETE_HEADERS
    )
    assert deleted.status_code == 200, deleted.text
    assert not folder.exists()
    stored = read_all_candles_without_cut(project / "data", "win")
    assert stored.volume.tolist() == [1, 2]
    repeat = client.delete("/api/v1/instruments/win/files/data", headers=DELETE_HEADERS)
    assert_error(repeat, 404, "file_not_found")
    unknown = client.delete(
        "/api/v1/instruments/win/files/missing", headers=DELETE_HEADERS
    )
    assert_error(unknown, 404, "file_not_found")


def test_list_reports_damaged_part_as_error_and_ignores_broken_hand_file(
    client, project
):
    assert (
        upload(client, "good", [row(datetime(2026, 12, 18, 9, 0))]).status_code == 201
    )
    assert upload(client, "bad", [row(datetime(2026, 12, 19, 9, 0))]).status_code == 201
    folder = project / "data" / "source" / "WIN_N" / "year=2026"
    (folder / "upload-bad.parquet").write_bytes(b"broken")
    (folder / "hand.parquet").write_bytes(b"broken hand")
    response = client.get("/api/v1/instruments/win/files")
    assert response.status_code == 200, response.text
    items = {item["file"]: item for item in response.json()["files"]}
    assert set(items) == {"bad", "good"}
    assert items["bad"]["error"] == "source_invalid"
    assert items["bad"]["candles"] is None
    assert items["bad"]["first_candle"] is None
    assert items["bad"]["last_candle"] is None
    assert items["bad"]["size_bytes"] == len(b"broken")
    assert items["good"]["error"] is None
    assert items["good"]["candles"] == 1
