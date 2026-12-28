import json
from contextlib import contextmanager
from datetime import datetime

import pytest
from files_support import (
    DELETE_HEADERS,
    assert_error,
    assert_unchanged,
    parquet_bytes,
    row,
    source_snapshot,
    upload,
)
from instruments_support import post_instrument

from strategy_lab import uploads
from strategy_lab.errors import SlabError
from strategy_lab.platform.file_lock import file_lock


def wdo_rows():
    return [row(datetime(2026, 12, 18, 9, 0), symbol="WDO$N", volume=4)]


@contextmanager
def received_upload(project):
    session = uploads.begin_upload(project, "wdo", "data")
    try:
        body = parquet_bytes(wdo_rows())
        session.raw_path.write_bytes(body)
        yield session, len(body)
    finally:
        uploads.close_upload(session)


def test_instrument_deleted_during_the_upload_receives_no_file(client, project):
    assert post_instrument(client).status_code == 201
    before = source_snapshot(project)
    with received_upload(project) as (session, size):
        deleted = client.delete("/api/v1/instruments/wdo", headers=DELETE_HEADERS)
        assert deleted.status_code == 200, deleted.text
        with pytest.raises(SlabError) as caught:
            uploads.publish_upload(session, size)
    assert caught.value.code == "instrument_not_found"
    assert_unchanged(project, before)


def test_sheet_changed_during_the_upload_refuses_the_file(client, project):
    assert post_instrument(client).status_code == 201
    before = source_snapshot(project)
    sheet = project / "configs" / "instruments" / "wdo.json"
    with received_upload(project) as (session, size):
        data = json.loads(sheet.read_text(encoding="utf-8"))
        data["source_folder"] = "OTHER_N"
        sheet.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(SlabError) as caught:
            uploads.publish_upload(session, size)
    assert caught.value.code == "source_busy"
    assert_unchanged(project, before)


def test_upload_during_an_import_is_refused_with_409(client, project):
    before = source_snapshot(project)
    data = project / "data"
    data.mkdir(exist_ok=True)
    with file_lock(data / "import.lock"):
        response = upload(client)
    assert_error(response, 409, "import_running")
    assert_unchanged(project, before)
