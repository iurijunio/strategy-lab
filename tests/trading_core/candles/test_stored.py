import os
import tempfile
from datetime import datetime, timedelta, timezone

import duckdb
import numpy as np
import pytest

from trading_core.candles.errors import CandleFileError
from trading_core.candles.stored import read_stored, write_stored

TS = [
    "2026-01-02T09:01:00",
    "2026-01-02T09:00:00",
    "2026-01-02T09:02:00",
]


def stored_columns(rows, types=None):
    types = types or {}
    names = ["ts", "open", "high", "low", "close", "volume"]
    defaults = ["TIMESTAMP", "BIGINT", "BIGINT", "BIGINT", "BIGINT", "BIGINT"]
    return [
        (name, types.get(name, default), [row[index] for row in rows])
        for index, (name, default) in enumerate(zip(names, defaults))
    ]


def test_write_sorted_and_roundtrip(make_candles, tmp_path):
    candles = make_candles(
        TS,
        [200, 100, 300],
        [210, 110, 310],
        [190, 90, 290],
        [205, 105, 305],
        [2, 1, 3],
    )
    path = tmp_path / "stored.parquet"
    write_stored(path, candles)
    assert list(tmp_path.iterdir()) == [path]
    stored = read_stored(path)
    expected = make_candles(
        [TS[1], TS[0], TS[2]],
        [100, 200, 300],
        [110, 210, 310],
        [90, 190, 290],
        [105, 205, 305],
        [1, 2, 3],
    )
    assert stored == expected
    assert list(stored.ts) == sorted(stored.ts)
    with tempfile.TemporaryDirectory() as temp:
        connection = duckdb.connect(":memory:", config={"temp_directory": temp})
        try:
            relation = connection.read_parquet(str(path))
            assert relation.columns == ["ts", "open", "high", "low", "close", "volume"]
            assert [str(item) for item in relation.types] == [
                "TIMESTAMP",
                "BIGINT",
                "BIGINT",
                "BIGINT",
                "BIGINT",
                "BIGINT",
            ]
            relation.close()
        finally:
            connection.close()


def test_write_uses_zstd(make_candles, tmp_path):
    candles = make_candles(TS[:1], [100], [110], [90], [105], [1])
    path = tmp_path / "stored.parquet"
    write_stored(path, candles)
    with tempfile.TemporaryDirectory() as temp:
        connection = duckdb.connect(":memory:", config={"temp_directory": temp})
        try:
            codecs = connection.sql(
                f"SELECT DISTINCT compression FROM parquet_metadata('{path.as_posix()}')"
            ).fetchall()
            assert codecs == [("ZSTD",)]
        finally:
            connection.close()


def test_refuses_existing_target(make_candles, tmp_path):
    candles = make_candles(TS[:1], [100], [110], [90], [105], [1])
    path = tmp_path / "stored.parquet"
    path.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        write_stored(path, candles)
    assert path.read_bytes() == b"keep"
    assert list(tmp_path.iterdir()) == [path]


def test_failed_write_leaves_no_file(make_candles, tmp_path, monkeypatch):
    candles = make_candles(TS[:1], [100], [110], [90], [105], [1])
    path = tmp_path / "stored.parquet"

    def broken_replace(source, target):
        raise OSError("rename failed")

    monkeypatch.setattr(os, "replace", broken_replace)
    with pytest.raises(OSError):
        write_stored(path, candles)
    assert list(tmp_path.iterdir()) == []


def test_quote_and_accent_folder(make_candles, tmp_path):
    folder = tmp_path / "pasta 'acentuada \u00e7\u00e3o'"
    folder.mkdir()
    path = folder / "arquivo '1'.parquet"
    candles = make_candles(TS[:1], [100], [110], [90], [105], [1])
    write_stored(path, candles)
    assert read_stored(path) == candles


def test_empty_roundtrip(make_candles, tmp_path):
    candles = make_candles([], [], [], [], [], [])
    path = tmp_path / "stored.parquet"
    write_stored(path, candles)
    assert read_stored(path) == candles


@pytest.mark.parametrize(
    "name,change",
    [
        ("close", "drop"),
        ("extra", "extra"),
        ("open", "double"),
        ("volume", "integer"),
        ("ts", "bigint"),
        ("ts", "timestamptz"),
    ],
)
def test_read_refuses_wrong_columns_or_types(write_table, tmp_path, name, change):
    now = datetime(2026, 1, 2, 9, 0)
    rows = [(now, 100, 110, 90, 105, 10)]
    if change == "drop":
        cols = [column for column in stored_columns(rows) if column[0] != name]
    elif change == "extra":
        cols = stored_columns(rows) + [("extra", "BIGINT", [1])]
    elif change == "double":
        cols = stored_columns(rows, {"open": "DOUBLE"})
    elif change == "integer":
        cols = stored_columns(rows, {"volume": "INTEGER"})
    elif change == "bigint":
        cols = stored_columns([(0, 100, 110, 90, 105, 10)], {"ts": "BIGINT"})
    else:
        aware = [(now.replace(tzinfo=timezone.utc), 100, 110, 90, 105, 10)]
        cols = stored_columns(aware, {"ts": "TIMESTAMPTZ"})
    path = write_table(tmp_path / "stored.parquet", cols)
    with pytest.raises(CandleFileError):
        read_stored(path)


def test_read_refuses_unsorted_content(write_table, tmp_path):
    now = datetime(2026, 1, 2, 9, 0)
    rows = [
        (now + timedelta(minutes=1), 100, 110, 90, 105, 10),
        (now, 100, 110, 90, 105, 20),
    ]
    path = write_table(tmp_path / "stored.parquet", stored_columns(rows))
    with pytest.raises(CandleFileError):
        read_stored(path)


def test_read_refuses_duplicate_content(write_table, tmp_path):
    now = datetime(2026, 1, 2, 9, 0)
    rows = [
        (now, 100, 110, 90, 105, 10),
        (now, 100, 110, 90, 105, 20),
    ]
    path = write_table(tmp_path / "stored.parquet", stored_columns(rows))
    with pytest.raises(CandleFileError):
        read_stored(path)


def test_read_refuses_null_content(write_table, tmp_path):
    now = datetime(2026, 1, 2, 9, 0)
    rows = [(now, 100, None, 90, 105, 10)]
    path = write_table(tmp_path / "stored.parquet", stored_columns(rows))
    with pytest.raises(CandleFileError):
        read_stored(path)


def test_read_refuses_missing_or_corrupt_file(tmp_path):
    with pytest.raises(CandleFileError):
        read_stored(tmp_path / "missing.parquet")
    corrupt = tmp_path / "corrupt.parquet"
    corrupt.write_bytes(b"not parquet")
    with pytest.raises(CandleFileError):
        read_stored(corrupt)


def test_stored_files_can_be_deleted_after_read(make_candles, tmp_path):
    path = tmp_path / "stored.parquet"
    write_stored(path, make_candles(TS[:1], [100], [110], [90], [105], [1]))
    read_stored(path)
    path.unlink()
    assert not path.exists()


def test_stored_files_can_be_deleted_after_failure(write_table, tmp_path):
    path = tmp_path / "stored.parquet"
    path.write_bytes(b"not parquet")
    with pytest.raises(CandleFileError):
        read_stored(path)
    path.unlink()
    assert not path.exists()
