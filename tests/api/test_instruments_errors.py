import json

import pytest

from instruments_support import (
    SHEET,
    WRITE_HEADERS,
    create_payload,
    files_snapshot,
    post_instrument,
    win_ranges,
)


def assert_error(response, status, code, field=None):
    assert response.status_code == status, response.text
    payload = response.json()
    assert payload["code"] == code
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    if field is not None:
        assert payload["field"] == field
    return payload


def test_existing_instrument_is_refused_with_instrument_exists(client, project):
    before = files_snapshot(project)
    assert_error(post_instrument(client, name="win"), 409, "instrument_exists")
    assert files_snapshot(project) == before
    created = post_instrument(client)
    assert created.status_code == 201
    before = files_snapshot(project)
    response = post_instrument(client, name="wdo")
    assert_error(response, 409, "instrument_exists")


@pytest.mark.parametrize(
    "name",
    [
        "con",
        "prn",
        "aux",
        "nul",
        "com1",
        "com9",
        "lpt1",
        "lpt9",
        "WDO",
        "wdo-1",
        "wdo one",
        "",
        "a" * 65,
        "a" * 5000,
    ],
)
def test_invalid_new_instrument_names_are_refused(client, project, name):
    before = files_snapshot(project)
    response = post_instrument(client, name=name)
    assert_error(response, 400, "config_invalid_value", "instrument")
    assert files_snapshot(project) == before


def test_existing_reserved_named_sheet_can_still_be_read(client, project):
    folder = project / "configs" / "instruments"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "con.json").write_text(json.dumps(SHEET), encoding="utf-8")
    listed = client.get("/api/v1/instruments")
    assert listed.status_code == 200
    items = {item["instrument"]: item for item in listed.json()["instruments"]}
    assert items["con"]["origin"] == "user"
    assert items["con"]["error"] is None
    shown = client.get("/api/v1/config", params={"name": "instruments/con"})
    assert shown.status_code == 200


@pytest.mark.parametrize("folder", ["win_n", "WIN_N", "Win_N"])
def test_duplicate_source_folder_ignoring_case_is_refused(client, project, folder):
    before = files_snapshot(project)
    sheet = dict(SHEET, source_folder=folder)
    response = post_instrument(client, sheet=sheet)
    assert_error(response, 400, "config_invalid_value", "source_folder")
    assert files_snapshot(project) == before


def test_duplicate_source_folder_against_user_instrument_is_refused(client, project):
    assert post_instrument(client).status_code == 201
    before = files_snapshot(project)
    sheet = dict(SHEET, source_folder="wdo_n")
    response = post_instrument(client, name="wdq", sheet=sheet)
    assert_error(response, 400, "config_invalid_value", "source_folder")
    assert files_snapshot(project) == before


def test_leftover_strategy_ranges_for_name_are_refused(client, project):
    path = project / "configs" / "strategies" / "channel_breakout.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"instruments": {"ghost": win_ranges(project)}}),
        encoding="utf-8",
    )
    before = files_snapshot(project)
    response = post_instrument(client, name="ghost")
    payload = assert_error(response, 400, "config_invalid_value", "instruments.ghost")
    assert payload["file"] == "configs/strategies/channel_breakout.json"
    assert files_snapshot(project) == before
    assert not (project / "configs" / "instruments" / "ghost.json").exists()


def test_ranges_from_refusals(client, project):
    before = files_snapshot(project)
    bad = post_instrument(client, ranges_from="Bad")
    assert_error(bad, 400, "config_invalid_value", "ranges_from")
    missing = post_instrument(client, ranges_from="nope")
    assert_error(missing, 404, "instrument_not_found")
    assert files_snapshot(project) == before


@pytest.mark.parametrize(
    "changes,code,field",
    [
        ({"source_folder": None}, "config_invalid_value", "source_folder"),
        ({"source_symbol": "x", "bogus": 1}, "config_unknown_field", "bogus"),
        ({"holdout_months": 0}, "config_invalid_value", "holdout_months"),
        ({"holdout_months": 10**30}, "config_invalid_value", "holdout_months"),
        (
            {"timeframes": ["M5", "bad"]},
            "config_invalid_value",
            "timeframes",
        ),
    ],
)
def test_invalid_sheet_values_are_refused(client, project, changes, code, field):
    sheet = dict(SHEET)
    sheet.update(changes)
    before = files_snapshot(project)
    response = post_instrument(client, sheet=sheet)
    assert_error(response, 400, code, field)
    assert files_snapshot(project) == before


def test_missing_required_sheet_field_is_refused(client, project):
    sheet = dict(SHEET)
    sheet.pop("source_folder")
    before = files_snapshot(project)
    response = post_instrument(client, sheet=sheet)
    assert_error(response, 400, "config_invalid_value", "source_folder")
    assert files_snapshot(project) == before


@pytest.mark.parametrize(
    "body",
    [
        [],
        {},
        {"instrument": "wdo", "ranges_from": "win"},
        {"instrument": "wdo", "sheet": [], "ranges_from": "win"},
        {"instrument": 1, "sheet": SHEET, "ranges_from": "win"},
        {"instrument": "wdo", "sheet": SHEET, "ranges_from": None},
        {**create_payload(), "extra": 1},
    ],
)
def test_wrong_body_shapes_are_usage_error(client, project, body):
    before = files_snapshot(project)
    response = client.post("/api/v1/instruments", json=body, headers=WRITE_HEADERS)
    assert_error(response, 400, "usage_error")
    assert files_snapshot(project) == before


def test_wrong_sheet_types_and_huge_json_number_are_400(client, project):
    before = files_snapshot(project)
    sheet = dict(SHEET, holdout_months="6")
    assert_error(
        post_instrument(client, sheet=sheet),
        400,
        "config_invalid_value",
        "holdout_months",
    )
    payload = create_payload()
    raw = json.dumps(payload).replace(
        '"holdout_months": 6', '"holdout_months": ' + "9" * 5000
    )
    response = client.post("/api/v1/instruments", content=raw, headers=WRITE_HEADERS)
    assert_error(response, 400, "usage_error")
    assert files_snapshot(project) == before


@pytest.mark.parametrize(
    "payload,field",
    [
        (create_payload(name="\ud800"), "instrument"),
        (create_payload(ranges_from="\ud800"), "ranges_from"),
        (
            create_payload(sheet=dict(SHEET, source_symbol="\ud800")),
            "sheet.source_symbol",
        ),
        (
            create_payload(
                sheet=dict(
                    SHEET,
                    stop_points={"default": {"from": "\ud800", "to": 100, "step": 1}},
                )
            ),
            "sheet.stop_points.default.from",
        ),
    ],
)
def test_surrogates_are_usage_error_not_500(client, project, payload, field):
    before = files_snapshot(project)
    raw = json.dumps(payload)
    response = client.post("/api/v1/instruments", content=raw, headers=WRITE_HEADERS)
    assert_error(response, 400, "usage_error", field)
    assert files_snapshot(project) == before


def test_repeated_json_key_is_usage_error(client, project):
    before = files_snapshot(project)
    raw = json.dumps(create_payload()).replace(
        '"instrument": "wdo"',
        '"instrument": "wdo", "instrument": "wdx"',
    )
    response = client.post("/api/v1/instruments", content=raw, headers=WRITE_HEADERS)
    assert_error(response, 400, "usage_error")
    assert files_snapshot(project) == before


def test_broken_strategy_refuses_creation_without_writes(client, project):
    path = project / "configs" / "strategies" / "channel_breakout.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{", encoding="utf-8")
    before = files_snapshot(project)
    response = post_instrument(client)
    assert_error(response, 400, "config_invalid_json")
    assert files_snapshot(project) == before
    assert not (project / "configs" / "instruments" / "wdo.json").exists()


def test_create_needs_client_header_json_type_and_allowed_origin(client, project):
    before = files_snapshot(project)
    body = create_payload()
    missing = client.post("/api/v1/instruments", json=body)
    assert_error(missing, 403, "origin_refused")
    wrong_origin = client.post(
        "/api/v1/instruments",
        json=body,
        headers={**WRITE_HEADERS, "Origin": "http://evil.example"},
    )
    assert_error(wrong_origin, 403, "origin_refused")
    wrong_type = client.post(
        "/api/v1/instruments",
        content=json.dumps(body),
        headers={"X-Slab-Client": "1", "Content-Type": "text/plain"},
    )
    assert_error(wrong_type, 400, "usage_error")
    assert files_snapshot(project) == before
