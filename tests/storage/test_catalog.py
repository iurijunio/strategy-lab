import sqlite3

import pytest

from strategy_lab.storage import database
from strategy_lab.storage.candles.catalog import (
    CatalogEntry,
    delete_instrument,
    list_entries,
    replace_months,
)


def make_entry(instrument="alpha", month="2026-11", **overrides):
    values = {
        "instrument": instrument,
        "month": month,
        "version": 1,
        "relative_path": f"candles/{instrument}/{month}/v1.parquet",
        "candle_format_version": 1,
        "signature": "ab12cd",
        "candle_count": 100,
        "first_ts": 1000,
        "last_ts": 2000,
        "price_scale": 1,
        "timezone": "UTC",
        "clock_offset_minutes": 0,
        "origin": "source/alpha",
        "imported_at": "2026-11-30T10:00:00+00:00",
    }
    values.update(overrides)
    return CatalogEntry(**values)


def test_entry_round_trips_all_fields(tmp_path):
    entry = make_entry(
        version=3,
        relative_path="candles/alpha/2026-11/v3.parquet",
        candle_format_version=2,
        signature="00ff",
        candle_count=250,
        first_ts=111,
        last_ts=999,
        price_scale=100,
        timezone="America/Sao_Paulo",
        clock_offset_minutes=360,
        origin="some/origin",
        imported_at="2026-12-01T08:30:00+00:00",
    )
    replace_months(tmp_path, "alpha", [entry])
    assert list_entries(tmp_path) == [entry]


def test_list_orders_by_instrument_and_month(tmp_path):
    replace_months(
        tmp_path,
        "beta",
        [make_entry("beta", "2026-10"), make_entry("beta", "2026-12")],
    )
    replace_months(
        tmp_path,
        "alpha",
        [make_entry("alpha", "2026-12"), make_entry("alpha", "2026-11")],
    )
    ordered = list_entries(tmp_path)
    assert [(e.instrument, e.month) for e in ordered] == [
        ("alpha", "2026-11"),
        ("alpha", "2026-12"),
        ("beta", "2026-10"),
        ("beta", "2026-12"),
    ]


def test_list_filters_one_instrument(tmp_path):
    replace_months(tmp_path, "alpha", [make_entry("alpha", "2026-11")])
    replace_months(tmp_path, "beta", [make_entry("beta", "2026-11")])
    assert list_entries(tmp_path, "alpha") == [make_entry("alpha", "2026-11")]
    assert list_entries(tmp_path, "missing") == []


def test_relative_path_stored_with_forward_slashes(tmp_path):
    entry = make_entry(
        relative_path="candles\\alpha\\2026-11\\v1.parquet",
    )
    replace_months(tmp_path, "alpha", [entry])
    stored = list_entries(tmp_path)
    assert [e.relative_path for e in stored] == ["candles/alpha/2026-11/v1.parquet"]


def test_replace_months_only_touches_given_months(tmp_path):
    replace_months(
        tmp_path,
        "alpha",
        [make_entry("alpha", "2026-11"), make_entry("alpha", "2026-12")],
    )
    replace_months(tmp_path, "beta", [make_entry("beta", "2026-11")])
    updated = make_entry("alpha", "2026-12", version=2, signature="ff")
    replace_months(tmp_path, "alpha", [updated])
    entries = list_entries(tmp_path)
    assert entries == [
        make_entry("alpha", "2026-11"),
        updated,
        make_entry("beta", "2026-11"),
    ]


def test_replace_months_swaps_multiple_months_at_once(tmp_path):
    replace_months(
        tmp_path,
        "alpha",
        [make_entry("alpha", "2026-11"), make_entry("alpha", "2026-12")],
    )
    replacements = [
        make_entry("alpha", "2026-11", version=2),
        make_entry("alpha", "2026-12", version=2),
    ]
    replace_months(tmp_path, "alpha", replacements)
    assert list_entries(tmp_path) == replacements


def test_replace_failure_midway_keeps_old_rows(tmp_path):
    original = [
        make_entry("alpha", "2026-11"),
        make_entry("alpha", "2026-12"),
    ]
    replace_months(tmp_path, "alpha", original)
    with database.open_database(tmp_path) as connection:
        connection.execute(
            "CREATE TRIGGER fail_month BEFORE INSERT ON candle_files "
            "WHEN NEW.month = '2026-12' "
            "BEGIN SELECT RAISE(ABORT, 'boom'); END"
        )
    replacements = [
        make_entry("alpha", "2026-11", version=2),
        make_entry("alpha", "2026-12", version=2),
    ]
    with pytest.raises(sqlite3.DatabaseError):
        replace_months(tmp_path, "alpha", replacements)
    assert list_entries(tmp_path) == original


def test_replace_rejects_entry_for_another_instrument(tmp_path):
    replace_months(tmp_path, "alpha", [make_entry("alpha", "2026-11")])
    with pytest.raises(ValueError):
        replace_months(tmp_path, "alpha", [make_entry("beta", "2026-11")])
    assert list_entries(tmp_path) == [make_entry("alpha", "2026-11")]


def test_delete_instrument_removes_only_that_instrument(tmp_path):
    replace_months(
        tmp_path,
        "alpha",
        [make_entry("alpha", "2026-11"), make_entry("alpha", "2026-12")],
    )
    replace_months(tmp_path, "beta", [make_entry("beta", "2026-11")])
    delete_instrument(tmp_path, "alpha")
    assert list_entries(tmp_path) == [make_entry("beta", "2026-11")]


def test_delete_failure_keeps_rows(tmp_path):
    original = [make_entry("alpha", "2026-11")]
    replace_months(tmp_path, "alpha", original)
    with database.open_database(tmp_path) as connection:
        connection.execute(
            "CREATE TRIGGER fail_delete BEFORE DELETE ON candle_files "
            "BEGIN SELECT RAISE(ABORT, 'boom'); END"
        )
    with pytest.raises(sqlite3.DatabaseError):
        delete_instrument(tmp_path, "alpha")
    assert list_entries(tmp_path) == original


def test_catalog_operations_close_database(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    captured = []
    original = database.sqlite3.connect

    def connect(*args, **kwargs):
        connection = original(*args, **kwargs)
        captured.append(connection)
        return connection

    monkeypatch.setattr(database.sqlite3, "connect", connect)
    replace_months(folder, "alpha", [make_entry("alpha", "2026-11")])
    list_entries(folder)
    delete_instrument(folder, "alpha")
    assert len(captured) == 3
    for connection in captured:
        with pytest.raises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")
