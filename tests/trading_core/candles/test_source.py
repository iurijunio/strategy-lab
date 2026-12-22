from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from trading_core.candles.errors import CandleFileError, SourceCandleError
from trading_core.candles.source import read_source

SYMBOL = "ALPHA$P"
START = datetime(2026, 1, 2, 9, 0)
END = datetime(2026, 1, 2, 10, 0)


def columns(rows):
    names = ["symbol", "ts", "open", "high", "low", "close", "volume"]
    types = ["VARCHAR", "TIMESTAMP", "BIGINT", "BIGINT", "BIGINT", "BIGINT", "BIGINT"]
    result = [
        (name, sql_type, [row[index] for row in rows])
        for index, (name, sql_type) in enumerate(zip(names, types))
    ]
    result.extend(
        [
            ("tick_volume", "BIGINT", [7 for _ in rows]),
            ("spread", "BIGINT", [1 for _ in rows]),
            ("src_ingest_id", "VARCHAR", ["x" for _ in rows]),
        ]
    )
    return result


def row(ts, open_, high, low, close, volume, symbol=SYMBOL):
    return (symbol, ts, open_, high, low, close, volume)


VALID = [
    row(START, 10000, 10025, 9975, 10025, 10),
    row(START + timedelta(minutes=1), 10025, 10050, 10000, 10050, 20),
]


def test_reads_sorted_window_ignoring_outside_rows(write_table, instrument, tmp_path):
    rows = [
        row(START + timedelta(minutes=2), 10050, 10075, 10025, 10050, 30),
        row(START - timedelta(minutes=1), 0, 0, 0, 0, -5, symbol="OTHER"),
        row(START, 10000, 10025, 9975, 10025, 10),
        row(START + timedelta(minutes=1), 10025, 10050, 10000, 10050, 20),
        row(END, 10050, 10075, 10025, 10050, 40, symbol="OTHER"),
    ]
    path = write_table(tmp_path / "source.parquet", columns(rows))
    candles = read_source([path], instrument, start=START, end=END)
    assert list(candles.ts) == [
        np.datetime64(START, "us"),
        np.datetime64(START + timedelta(minutes=1), "us"),
        np.datetime64(START + timedelta(minutes=2), "us"),
    ]
    assert candles.open.tolist() == [10000, 10025, 10050]
    assert candles.high.tolist() == [10025, 10050, 10075]
    assert candles.low.tolist() == [9975, 10000, 10025]
    assert candles.close.tolist() == [10025, 10050, 10050]
    assert candles.volume.tolist() == [10, 20, 30]
    assert candles.ts.dtype == np.dtype("datetime64[us]")
    for name in ("open", "high", "low", "close", "volume"):
        assert getattr(candles, name).dtype == np.dtype("int64")


def test_start_optional_and_end_exclusive(write_table, instrument, tmp_path):
    rows = [
        row(START - timedelta(minutes=5), 10000, 10025, 9975, 10025, 10),
        row(END - timedelta(minutes=1), 10000, 10025, 9975, 10025, 20),
        row(END, 10000, 10025, 9975, 10025, 30),
    ]
    path = write_table(tmp_path / "source.parquet", columns(rows))
    candles = read_source([path], instrument, end=END)
    assert candles.volume.tolist() == [10, 20]


def test_end_boundary_and_empty_window(write_table, instrument, tmp_path):
    path = write_table(tmp_path / "source.parquet", columns(VALID))
    exact_start = read_source(
        [path], instrument, start=START, end=START + timedelta(minutes=1)
    )
    assert exact_start.volume.tolist() == [10]
    empty = read_source(
        [path], instrument, start=datetime(2026, 1, 3), end=datetime(2026, 1, 4)
    )
    assert len(empty) == 0
    assert empty.ts.dtype == np.dtype("datetime64[us]")


def test_multiple_paths_merged_and_sorted(write_table, instrument, tmp_path):
    first = write_table(
        tmp_path / "one.parquet",
        columns(
            [
                VALID[1],
                row(START + timedelta(minutes=2), 10050, 10075, 10025, 10050, 30),
            ]
        ),
    )
    second = write_table(tmp_path / "two.parquet", columns([VALID[0]]))
    candles = read_source([first, second], instrument, start=START, end=END)
    assert candles.volume.tolist() == [10, 20, 30]


@pytest.mark.parametrize(
    "bad,kind",
    [
        ([row(START, 10000, None, 9975, 10025, 10)], "null_field"),
        ([row(START, 10000, 10025, 9975, 10025, None)], "null_field"),
        (
            [
                row(START, 10000, 10025, 9975, 10025, 10),
                row(START, 10000, 10025, 9975, 10025, 20),
            ],
            "repeated_ts",
        ),
        (
            [row(START.replace(second=30), 10000, 10025, 9975, 10025, 10)],
            "not_full_minute",
        ),
        ([row(START, 0, 10025, 9975, 10025, 10)], "price_not_positive"),
        ([row(START, 10000, 10025, 9975, 10001, 10)], "price_not_on_tick"),
        ([row(START, 10050, 10025, 9975, 10025, 10)], "inconsistent_high_low"),
        ([row(START, 10000, 10025, 10000, 10100, 10)], "inconsistent_high_low"),
        ([row(START, 10000, 10025, 10100, 10025, 10)], "inconsistent_high_low"),
        ([row(START, 10000, 10050, 10025, 10025, 10)], "inconsistent_high_low"),
        ([row(START, 10000, 10050, 10000, 9975, 10)], "inconsistent_high_low"),
        ([row(START, 10000, 10025, 9975, 10025, -1)], "negative_volume"),
        ([row(START, 10000, 10025, 9975, 10025, 10, symbol="OTHER")], "wrong_symbol"),
    ],
)
def test_rejects_each_invalid_kind(write_table, instrument, tmp_path, bad, kind):
    path = write_table(tmp_path / "bad.parquet", columns(bad))
    with pytest.raises(SourceCandleError) as caught:
        read_source([path], instrument, start=START, end=END)
    error = caught.value
    assert error.kind == kind
    assert error.total == 1 or (kind == "repeated_ts" and error.total == 2)
    assert 1 <= len(error.examples) <= 5
    assert all(isinstance(example, str) and example for example in error.examples)


def test_error_counts_all_and_caps_examples(write_table, instrument, tmp_path):
    bad = [
        row(START + timedelta(minutes=index), 0, 10025, 9975, 10025, 10)
        for index in range(7)
    ]
    path = write_table(tmp_path / "bad.parquet", columns(bad))
    with pytest.raises(SourceCandleError) as caught:
        read_source([path], instrument, start=START, end=END)
    assert caught.value.kind == "price_not_positive"
    assert caught.value.total == 7
    assert len(caught.value.examples) == 5
    assert "09:00" in caught.value.examples[0]


def test_empty_ts_is_rejected(write_table, instrument, tmp_path):
    rows = [*VALID, row(None, 10000, 10025, 9975, 10025, 10)]
    path = write_table(tmp_path / "bad.parquet", columns(rows))
    with pytest.raises(SourceCandleError) as caught:
        read_source([path], instrument, start=START, end=END)
    assert caught.value.kind == "null_field"
    assert caught.value.total == 1
    assert "field=ts" in caught.value.examples[0]


def test_every_file_must_have_the_right_types(write_table, instrument, tmp_path):
    good = write_table(tmp_path / "good.parquet", columns([VALID[0]]))
    bad_columns = [
        (name, "DOUBLE", [10025.4]) if name == "open" else (name, sql_type, values)
        for name, sql_type, values in columns([VALID[1]])
    ]
    bad = write_table(tmp_path / "bad.parquet", bad_columns)
    with pytest.raises(CandleFileError):
        read_source([good, bad], instrument, start=START, end=END)


def test_invalid_rows_outside_window_are_ignored(write_table, instrument, tmp_path):
    rows = [
        row(START - timedelta(minutes=1), 0, 1, 2, 3, -1, symbol="OTHER"),
        VALID[0],
        row(END, 0, 1, 2, 3, -1, symbol="OTHER"),
    ]
    path = write_table(tmp_path / "source.parquet", columns(rows))
    candles = read_source([path], instrument, start=START, end=END)
    assert candles.volume.tolist() == [10]


def test_missing_column_rejected(write_table, instrument, tmp_path):
    incomplete = [column for column in columns(VALID) if column[0] != "close"]
    path = write_table(tmp_path / "bad.parquet", incomplete)
    with pytest.raises(CandleFileError):
        read_source([path], instrument, start=START, end=END)


@pytest.mark.parametrize(
    "name,sql_type,values",
    [
        ("open", "DOUBLE", [10000.0, 10025.0]),
        ("volume", "VARCHAR", ["10", "20"]),
        (
            "ts",
            "TIMESTAMPTZ",
            [START.replace(tzinfo=timezone.utc), END.replace(tzinfo=timezone.utc)],
        ),
        ("symbol", "INTEGER", [1, 2]),
    ],
)
def test_wrong_source_types_rejected(
    write_table, instrument, tmp_path, name, sql_type, values
):
    cols = columns(VALID)
    cols = [
        (
            column_name,
            sql_type if column_name == name else old_type,
            values if column_name == name else column_values,
        )
        for column_name, old_type, column_values in cols
    ]
    path = write_table(tmp_path / "bad.parquet", cols)
    with pytest.raises(CandleFileError):
        read_source([path], instrument, start=START, end=END)


def test_unreadable_source_rejected(tmp_path, instrument):
    missing = tmp_path / "missing.parquet"
    with pytest.raises(CandleFileError):
        read_source([missing], instrument, end=END)
    corrupt = tmp_path / "corrupt.parquet"
    corrupt.write_bytes(b"not a parquet file")
    with pytest.raises(CandleFileError):
        read_source([corrupt], instrument, end=END)


def test_quote_and_accent_folder(write_table, instrument, tmp_path):
    folder = tmp_path / "pasta 'acentuada \u00e7\u00e3o'"
    path = write_table(folder / "fonte '1'.parquet", columns(VALID))
    candles = read_source([path], instrument, start=START, end=END)
    assert candles.volume.tolist() == [10, 20]


def test_source_files_can_be_deleted_after_read(write_table, instrument, tmp_path):
    path = write_table(tmp_path / "source.parquet", columns(VALID))
    candles = read_source([path], instrument, start=START, end=END)
    assert len(candles) == 2
    path.unlink()
    assert not path.exists()


def test_source_files_can_be_deleted_after_invalid_candles(
    write_table, instrument, tmp_path
):
    path = write_table(
        tmp_path / "bad.parquet",
        columns([row(START, 0, 10025, 9975, 10025, 10)]),
    )
    with pytest.raises(SourceCandleError):
        read_source([path], instrument, start=START, end=END)
    path.unlink()
    assert not path.exists()


def test_source_files_can_be_deleted_after_malformed_file(
    write_table, instrument, tmp_path
):
    incomplete = [column for column in columns(VALID) if column[0] != "volume"]
    path = write_table(tmp_path / "bad.parquet", incomplete)
    with pytest.raises(CandleFileError):
        read_source([path], instrument, start=START, end=END)
    path.unlink()
    assert not path.exists()
