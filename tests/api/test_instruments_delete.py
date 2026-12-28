import json

from instruments_support import (
    SHEET,
    WRITE_HEADERS,
    files_snapshot,
    post_instrument,
)

from strategy_lab.storage.candles.catalog import CatalogEntry, replace_months
from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.attempts import list_attempts, write_attempt
from strategy_lab.storage.queue.tasks import change_state, create_task

DELETE_FIELDS = {
    "instrument",
    "deleted_candles",
    "deleted_months",
    "strategies",
    "sheet_deleted",
}


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    payload = response.json()
    assert payload["code"] == code
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    return payload


def test_delete_factory_instrument_is_refused(client, project):
    before = files_snapshot(project)
    response = client.delete("/api/v1/instruments/win", headers=WRITE_HEADERS)
    assert_error(response, 409, "instrument_is_factory")
    assert files_snapshot(project) == before


def test_delete_unknown_and_malformed_names_are_not_found(client, project):
    before = files_snapshot(project)
    for name in ("missing", "Bad", "con", "a" * 100):
        response = client.delete(f"/api/v1/instruments/{name}", headers=WRITE_HEADERS)
        assert_error(response, 404, "instrument_not_found")
    assert files_snapshot(project) == before


def test_delete_refused_with_any_existing_search_state(client, project):
    created = post_instrument(client)
    assert created.status_code == 201
    data_path = project / "data"
    data_path.mkdir()
    ids = []
    ids.append(create_task(data_path, "search", "channel_breakout", "wdo").id)
    running = create_task(data_path, "search", "channel_breakout", "wdo")
    change_state(data_path, running.id, "queued", "running")
    ids.append(running.id)
    paused = create_task(data_path, "search", "channel_breakout", "wdo")
    change_state(data_path, paused.id, "queued", "paused")
    ids.append(paused.id)
    done = create_task(data_path, "search", "channel_breakout", "wdo")
    change_state(data_path, done.id, "queued", "running")
    change_state(data_path, done.id, "running", "done")
    ids.append(done.id)
    failed = create_task(data_path, "search", "channel_breakout", "wdo")
    change_state(data_path, failed.id, "queued", "running")
    change_state(
        data_path,
        failed.id,
        "running",
        "failed",
        failure_code="source_invalid",
    )
    ids.append(failed.id)
    cancelled = create_task(data_path, "search", "channel_breakout", "wdo")
    change_state(data_path, cancelled.id, "queued", "cancelled")
    ids.append(cancelled.id)
    response = client.delete("/api/v1/instruments/wdo", headers=WRITE_HEADERS)
    payload = assert_error(response, 409, "instrument_in_use")
    assert payload["searches"] == ids
    assert (project / "configs" / "instruments" / "wdo.json").is_file()
    assert (project / "configs" / "strategies" / "channel_breakout.json").is_file()
    listed = client.get("/api/v1/instruments").json()["instruments"]
    item = next(item for item in listed if item["instrument"] == "wdo")
    assert item["searches"] == ids


def test_delete_removes_candles_ranges_and_sheet_but_keeps_attempts(client, project):
    factory = project / "configs" / "defaults" / "strategies" / "channel_breakout.json"
    factory_before = factory.read_bytes()
    created = post_instrument(client)
    assert created.status_code == 201
    data_path = project / "data"
    data_path.mkdir()
    folder = data_path / "candles" / "wdo" / "2026-01"
    folder.mkdir(parents=True)
    (folder / "v1.parquet").write_bytes(b"candle")
    entry = CatalogEntry(
        instrument="wdo",
        month="2026-01",
        version=1,
        relative_path="candles/wdo/2026-01/v1.parquet",
        candle_format_version=1,
        signature="sig",
        candle_count=123,
        first_ts=0,
        last_ts=1,
        price_scale=1,
        timezone="UTC",
        clock_offset_minutes=0,
        origin="test",
        imported_at="2026-01-01T00:00:00+00:00",
    )
    replace_months(data_path, "wdo", [entry])
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            write_attempt(
                transaction,
                strategy="channel_breakout",
                instrument="wdo",
                attempt_date="2026-01-01",
                task_id=1,
                round_number=1,
                task_type="search",
                tests=1,
                regions_evaluated=1,
                tests_without_acceptable_region=0,
                sharpe_count=0,
                sharpe_mean=None,
                sharpe_variance=None,
                sharpe_best=None,
            )
    response = client.delete("/api/v1/instruments/wdo", headers=WRITE_HEADERS)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert set(payload) == DELETE_FIELDS
    assert type(payload["instrument"]) is str and payload["instrument"] == "wdo"
    assert type(payload["deleted_candles"]) is int
    assert payload["deleted_candles"] == 123
    assert type(payload["deleted_months"]) is int
    assert payload["deleted_months"] == 1
    assert payload["strategies"] == ["strategies/channel_breakout"]
    assert type(payload["strategies"]) is list
    assert type(payload["sheet_deleted"]) is bool
    assert payload["sheet_deleted"] is True
    assert not (project / "configs" / "instruments" / "wdo.json").exists()
    assert not (project / "configs" / "strategies" / "channel_breakout.json").exists()
    assert not (data_path / "candles" / "wdo").exists()
    attempts = list_attempts(data_path)
    assert [(row.instrument, row.task_id) for row in attempts] == [("wdo", 1)]
    assert factory.read_bytes() == factory_before
    assert not (project / "configs" / "defaults" / "instruments" / "wdo.json").exists()


def test_delete_keeps_other_user_strategy_fields_and_ranges(client, project):
    path = project / "configs" / "strategies" / "channel_breakout.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"exit_modes": ["reverse"]}', encoding="utf-8")
    created = post_instrument(client)
    assert created.status_code == 201
    assert (
        post_instrument(
            client,
            name="wdq",
            sheet=dict(SHEET, source_folder="WDQ_N", source_symbol="WDQ$N"),
        ).status_code
        == 201
    )
    response = client.delete("/api/v1/instruments/wdo", headers=WRITE_HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["strategies"] == ["strategies/channel_breakout"]
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["exit_modes"] == ["reverse"]
    assert set(data["instruments"]) == {"wdq"}
    assert (project / "configs" / "instruments" / "wdo.json").exists() is False
    assert (project / "configs" / "instruments" / "wdq.json").is_file()


def test_delete_requires_client_header(client, project):
    assert post_instrument(client).status_code == 201
    before = files_snapshot(project)
    response = client.delete("/api/v1/instruments/wdo")
    assert_error(response, 403, "origin_refused")
    assert files_snapshot(project) == before
