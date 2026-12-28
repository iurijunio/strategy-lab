import json

from instruments_support import (
    SHEET,
    WRITE_HEADERS,
    files_snapshot,
    post_instrument,
    win_ranges,
)

LIST_FIELDS = {"instrument", "origin", "searches", "error"}
CREATE_FIELDS = {"instrument", "origin", "strategies", "warnings"}
DELETE_FIELDS = {
    "instrument",
    "deleted_candles",
    "deleted_months",
    "strategies",
    "sheet_deleted",
}


def assert_instrument_item(item):
    assert set(item) == LIST_FIELDS
    assert type(item["instrument"]) is str and item["instrument"]
    assert type(item["origin"]) is str and item["origin"] in {"factory", "user"}
    assert type(item["searches"]) is list
    assert all(type(value) is int for value in item["searches"])
    assert item["error"] is None or type(item["error"]) is str


def test_list_instruments_fields_types_and_no_side_effects(client, project):
    before = files_snapshot(project)
    response = client.get("/api/v1/instruments")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"instruments"}
    assert type(payload["instruments"]) is list
    assert [item["instrument"] for item in payload["instruments"]] == ["win"]
    item = payload["instruments"][0]
    assert_instrument_item(item)
    assert item == {
        "instrument": "win",
        "origin": "factory",
        "searches": [],
        "error": None,
    }
    assert files_snapshot(project) == before
    assert not (project / "data").exists()


def test_list_shows_created_instrument_and_searches_using_it(client, project):
    created = post_instrument(client)
    assert created.status_code == 201
    search = client.post(
        "/api/v1/searches",
        json={
            "strategy": "channel_breakout",
            "instrument": "wdo",
            "run": False,
        },
        headers=WRITE_HEADERS,
    )
    assert search.status_code == 200
    search_id = search.json()["id"]
    response = client.get("/api/v1/instruments")
    assert response.status_code == 200
    items = {item["instrument"]: item for item in response.json()["instruments"]}
    assert set(items) == {"win", "wdo"}
    assert_instrument_item(items["win"])
    assert_instrument_item(items["wdo"])
    assert items["wdo"] == {
        "instrument": "wdo",
        "origin": "user",
        "searches": [search_id],
        "error": None,
    }


def test_broken_sheet_and_strategy_fill_error_without_breaking_list(client, project):
    folder = project / "configs" / "instruments"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "broken.json").write_text("{", encoding="utf-8")
    response = client.get("/api/v1/instruments")
    assert response.status_code == 200
    items = {item["instrument"]: item for item in response.json()["instruments"]}
    assert set(items) == {"broken", "win"}
    assert items["broken"]["error"] == "config_invalid_json"
    assert items["broken"]["origin"] == "user"
    assert items["win"]["error"] is None
    strategies = project / "configs" / "strategies"
    strategies.mkdir(parents=True, exist_ok=True)
    (strategies / "channel_breakout.json").write_text("{", encoding="utf-8")
    response = client.get("/api/v1/instruments")
    assert response.status_code == 200
    items = {item["instrument"]: item for item in response.json()["instruments"]}
    assert set(items) == {"broken", "win"}
    assert items["broken"]["error"] == "config_invalid_json"
    assert items["win"]["error"] == "config_invalid_json"
    assert items["win"]["origin"] == "factory"


def test_create_fields_types_and_copies_ranges(client, project):
    factory_strategy = (
        project / "configs" / "defaults" / "strategies" / "channel_breakout.json"
    )
    factory_before = factory_strategy.read_bytes()
    response = post_instrument(client)
    assert response.status_code == 201
    payload = response.json()
    assert set(payload) == CREATE_FIELDS
    assert type(payload["instrument"]) is str and payload["instrument"] == "wdo"
    assert type(payload["origin"]) is str and payload["origin"] == "user"
    assert payload["strategies"] == ["strategies/channel_breakout"]
    assert type(payload["strategies"]) is list
    assert type(payload["warnings"]) is list
    assert payload["warnings"]
    assert all(type(text) is str for text in payload["warnings"])
    assert "point" in payload["warnings"][0].lower()
    sheet_path = project / "configs" / "instruments" / "wdo.json"
    assert json.loads(sheet_path.read_text(encoding="utf-8")) == SHEET
    user_strategy = project / "configs" / "strategies" / "channel_breakout.json"
    data = json.loads(user_strategy.read_text(encoding="utf-8"))
    assert set(data) == {"instruments"}
    assert set(data["instruments"]) == {"wdo"}
    expected = json.loads(factory_strategy.read_text(encoding="utf-8"))["instruments"][
        "win"
    ]
    assert data["instruments"]["wdo"] == expected
    assert factory_strategy.read_bytes() == factory_before


def test_created_instrument_can_be_read_and_changed_through_config(client, project):
    created = post_instrument(client)
    assert created.status_code == 201
    shown = client.get("/api/v1/config", params={"name": "instruments/wdo"})
    assert shown.status_code == 200
    assert set(shown.json()["fields"]) == set(SHEET)
    assert shown.json()["fields"]["holdout_months"]["origin"] == "user"
    changed = client.patch(
        "/api/v1/config",
        params={"name": "instruments/wdo"},
        json={"changes": {"holdout_months": 2}},
        headers=WRITE_HEADERS,
    )
    assert changed.status_code == 200
    payload = changed.json()
    assert payload["name"] == "instruments/wdo"
    assert payload["fields"]["holdout_months"]["value"] == 2
    assert payload["fields"]["holdout_months"]["origin"] == "user"
    assert payload["fields"]["source_folder"]["value"] == "WDO_N"
    stored = json.loads(
        (project / "configs" / "instruments" / "wdo.json").read_text(encoding="utf-8")
    )
    assert set(stored) == set(SHEET)
    assert stored["holdout_months"] == 2
    assert stored["source_folder"] == "WDO_N"


def test_create_then_delete_leaves_configs_and_data_as_before(client, project):
    before = files_snapshot(project)
    created = post_instrument(client)
    assert created.status_code == 201
    deleted = client.delete("/api/v1/instruments/wdo", headers=WRITE_HEADERS)
    assert deleted.status_code == 200
    assert files_snapshot(project) == before
    assert not (project / "data").exists()
    assert not (project / "configs" / "instruments" / "wdo.json").exists()
    assert not (project / "configs" / "strategies" / "channel_breakout.json").exists()


def test_create_skips_strategies_without_origin_ranges(client, project):
    factory = project / "configs" / "defaults" / "strategies" / "channel_breakout.json"
    data = json.loads(factory.read_text(encoding="utf-8"))
    data["instruments"] = {"alpha": win_ranges(project)}
    factory.write_text(json.dumps(data), encoding="utf-8")
    response = post_instrument(client)
    assert response.status_code == 201
    assert response.json()["strategies"] == []
    assert response.json()["warnings"]
    assert not (project / "configs" / "strategies" / "channel_breakout.json").exists()
    assert (project / "configs" / "instruments" / "wdo.json").is_file()
