import os
import subprocess
from datetime import datetime

import pytest

from files_support import (
    DELETE_HEADERS,
    UPLOAD_HEADERS,
    assert_error,
    assert_unchanged,
    parquet_bytes,
    row,
    snapshot,
    source_snapshot,
    upload,
    write_parquet,
)


@pytest.mark.parametrize(
    "rows",
    [
        [row(datetime(2026, 12, 18, 9, 0), symbol="OTHER$N")],
        [
            row(datetime(2026, 12, 18, 9, 0), volume=1),
            row(datetime(2026, 12, 18, 9, 0), volume=2),
        ],
        [row(datetime(2026, 12, 18, 9, 0).replace(second=30))],
        [row(datetime(2026, 12, 18, 9, 0), open_=100001, high=100010, low=99995)],
        [row(datetime(2026, 12, 18, 9, 0), high=99990, low=100010)],
        [row(datetime(2026, 12, 18, 9, 0), volume=-1)],
        [row(datetime(2026, 12, 18, 9, 0), open_=0, high=5, low=-5, close=0)],
    ],
)
def test_invalid_uploaded_candles_change_nothing(client, project, rows):
    before = source_snapshot(project)
    response = upload(client, "data", rows)
    assert_error(response, 422, "source_invalid")
    assert_unchanged(project, before)


@pytest.mark.parametrize("body", [b"", b"not parquet"])
def test_invalid_parquet_body_changes_nothing(client, project, body):
    before = source_snapshot(project)
    response = client.post(
        "/api/v1/instruments/win/files",
        params={"name": "data"},
        content=body,
        headers=UPLOAD_HEADERS,
    )
    assert_error(response, 422, "source_invalid")
    assert_unchanged(project, before)


def test_overlap_with_hand_placed_minute_is_refused_without_changes(client, project):
    hand = write_parquet(
        project / "data" / "source" / "WIN_N" / "year=2026" / "hand.parquet",
        [row(datetime(2026, 2, 2, 9, 0), volume=5)],
    )
    hand_before = hand.read_bytes()
    before = source_snapshot(project)
    response = upload(client, "data", [row(datetime(2026, 2, 2, 9, 0))])
    payload = assert_error(response, 422, "source_invalid")
    assert "2026-02-02T09:00:00" in payload["message"]
    assert hand.read_bytes() == hand_before
    assert_unchanged(project, before)


def test_publish_failure_halfway_removes_moved_parts(client, project, monkeypatch):
    import strategy_lab.uploads.publish as publish_module

    original = publish_module.move_atomic
    calls = {"count": 0}

    def failing(source, target):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("disk full")
        return original(source, target)

    monkeypatch.setattr(publish_module, "move_atomic", failing)
    before = source_snapshot(project)
    response = upload(
        client,
        "data",
        [
            row(datetime(2025, 12, 31, 9, 0)),
            row(datetime(2026, 1, 1, 9, 0)),
        ],
    )
    assert_error(response, 500, "internal_error")
    assert_unchanged(project, before)


def test_repeated_name_is_refused_without_changes(client, project):
    first = upload(client, "data", [row(datetime(2026, 12, 18, 9, 0))])
    assert first.status_code == 201
    before = source_snapshot(project)
    second = upload(client, "data", [row(datetime(2026, 12, 19, 9, 0))])
    assert_error(second, 409, "file_exists")
    assert_unchanged(project, before)
    with_extension = upload(client, "data.parquet", [row(datetime(2026, 12, 20, 9, 0))])
    assert_error(with_extension, 409, "file_exists")
    assert_unchanged(project, before)


@pytest.mark.parametrize("suffix", [".novo", ".velho"])
def test_sibling_marker_folder_is_refused(client, project, suffix):
    marker = project / "data" / "source" / f"WIN_N{suffix}"
    marker.mkdir(parents=True)
    before = source_snapshot(project)
    response = upload(client, "data", [row(datetime(2026, 12, 18, 9, 0))])
    assert_error(response, 409, "source_busy")
    assert_unchanged(project, before)


def make_junction(link, target):
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        command = f'cmd /c mklink /J "{link}" "{target}"'
        assert subprocess.run(command, shell=True, capture_output=True).returncode == 0
    else:
        os.symlink(target, link, target_is_directory=True)


@pytest.mark.parametrize("where", ["source", "folder", "year"])
def test_links_are_refused(client, project, tmp_path, where):
    outside = tmp_path / "outside"
    outside.mkdir()
    source = project / "data" / "source"
    if where == "source":
        link = source
    elif where == "folder":
        source.mkdir(parents=True)
        link = source / "WIN_N"
    else:
        (source / "WIN_N").mkdir(parents=True)
        link = source / "WIN_N" / "year=2026"
    make_junction(link, outside)
    before = snapshot(outside)
    response = upload(client, "data", [row(datetime(2026, 12, 18, 9, 0))])
    assert_error(response, 422, "source_invalid")
    assert snapshot(outside) == before


@pytest.mark.parametrize(
    "name",
    [
        "Bad",
        "",
        "a.b",
        "a" * 65,
        "a b",
        "../x",
        "a/b",
        ".parquet",
        "a.parquet.parquet",
    ],
)
def test_invalid_names_are_usage_error(client, project, name):
    before = source_snapshot(project)
    response = upload(client, name, [row(datetime(2026, 12, 18, 9, 0))])
    assert_error(response, 400, "usage_error", "name")
    assert_unchanged(project, before)


def test_missing_or_repeated_name_is_usage_error(client, project):
    before = source_snapshot(project)
    missing = client.post(
        "/api/v1/instruments/win/files",
        content=parquet_bytes([row(datetime(2026, 12, 18, 9, 0))]),
        headers=UPLOAD_HEADERS,
    )
    assert_error(missing, 400, "usage_error", "name")
    repeated = client.post(
        "/api/v1/instruments/win/files",
        params=[("name", "a"), ("name", "b")],
        content=parquet_bytes([row(datetime(2026, 12, 18, 9, 0))]),
        headers=UPLOAD_HEADERS,
    )
    assert_error(repeated, 400, "usage_error", "name")
    assert_unchanged(project, before)


@pytest.mark.parametrize("instrument", ["missing", "Bad", "con", "a" * 100])
def test_unknown_or_bad_instrument_is_not_found(client, project, instrument):
    before = source_snapshot(project)
    posted = upload(client, "data", instrument=instrument)
    assert_error(posted, 404, "instrument_not_found")
    listed = client.get(f"/api/v1/instruments/{instrument}/files")
    assert_error(listed, 404, "instrument_not_found")
    deleted = client.delete(
        f"/api/v1/instruments/{instrument}/files/data", headers=DELETE_HEADERS
    )
    assert_error(deleted, 404, "instrument_not_found")
    assert_unchanged(project, before)


def test_protection_and_content_type_rules_for_upload(client, project):
    body = parquet_bytes([row(datetime(2026, 12, 18, 9, 0))])
    before = source_snapshot(project)
    missing_client = client.post(
        "/api/v1/instruments/win/files",
        params={"name": "data"},
        content=body,
        headers={"Content-Type": "application/vnd.apache.parquet"},
    )
    assert_error(missing_client, 403, "origin_refused")
    bad_origin = client.post(
        "/api/v1/instruments/win/files",
        params={"name": "data"},
        content=body,
        headers={**UPLOAD_HEADERS, "Origin": "http://evil.example"},
    )
    assert_error(bad_origin, 403, "origin_refused")
    json_type = upload(
        client,
        "data",
        headers={"X-Slab-Client": "1", "Content-Type": "application/json"},
    )
    assert_error(json_type, 400, "usage_error")
    missing_type = client.post(
        "/api/v1/instruments/win/files",
        params={"name": "data"},
        content=body,
        headers={"X-Slab-Client": "1"},
    )
    assert_error(missing_type, 400, "usage_error")
    other_route = client.post(
        "/api/v1/instruments",
        content=b"{}",
        headers=UPLOAD_HEADERS,
    )
    assert_error(other_route, 400, "usage_error")
    assert_unchanged(project, before)
    preflight = client.options(
        "/api/v1/instruments/win/files",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type, X-Slab-Client",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "content-type" in preflight.headers["access-control-allow-headers"].lower()
