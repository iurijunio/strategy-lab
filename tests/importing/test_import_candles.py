from datetime import datetime, timezone

from strategy_lab.importing import import_candles
from strategy_lab.storage.candles.reader import (
    CANDLE_FORMAT_VERSION,
    read_all_candles_without_cut,
)
from strategy_lab.storage.candles.catalog import list_entries
from trading_core.candles.signature import signature


def base_now():
    return datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def test_first_import_sorts_unsorted_source(instrument, source, data_path, micros):
    rows = [
        source.row(datetime(2026, 12, 18, 9, 2), volume=3),
        source.row(datetime(2026, 12, 18, 9, 0), volume=1),
        source.row(datetime(2026, 12, 18, 9, 1), volume=2),
        source.row(datetime(2026, 12, 19, 10, 0), volume=4),
        source.row(datetime(2026, 12, 21, 0, 0), volume=9),
    ]
    source.write(instrument, 2026, rows)
    before = source.hashes(instrument)
    result = import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert result.instrument == "alpha"
    assert result.added == 4
    assert result.corrected == 0
    assert result.months_written == ("2026-12",)
    assert result.total == 4
    assert result.first_ts == micros(datetime(2026, 12, 18, 9, 0))
    assert result.last_ts == micros(datetime(2026, 12, 19, 10, 0))
    stored = read_all_candles_without_cut(data_path, "alpha")
    assert [str(value) for value in stored.ts] == [
        "2026-12-18T09:00:00.000000",
        "2026-12-18T09:01:00.000000",
        "2026-12-18T09:02:00.000000",
        "2026-12-19T10:00:00.000000",
    ]
    assert stored.volume.tolist() == [1, 2, 3, 4]
    entries = list_entries(data_path, "alpha")
    assert len(entries) == 1
    entry = entries[0]
    assert entry.month == "2026-12"
    assert entry.version == 1
    assert entry.relative_path == "candles/alpha/2026-12/v1.parquet"
    assert entry.candle_format_version == CANDLE_FORMAT_VERSION
    assert entry.candle_count == 4
    assert entry.signature == signature(stored)
    assert entry.price_scale == 100
    assert entry.timezone == "UTC"
    assert entry.clock_offset_minutes == -180
    assert source.hashes(instrument) == before
    assert list(data_path.glob(".import-tmp-*")) == []


def test_today_excluded_on_instrument_clock(instrument, source, data_path):
    now = datetime(2026, 12, 21, 1, 0, tzinfo=timezone.utc)
    rows = [
        source.row(datetime(2026, 12, 19, 23, 59), volume=1),
        source.row(datetime(2026, 12, 20, 0, 0), volume=2),
        source.row(datetime(2026, 12, 20, 12, 0), volume=3),
        source.row(datetime(2026, 12, 21, 9, 0), volume=4),
    ]
    source.write(instrument, 2026, rows)
    result = import_candles(data_path, source.root, "alpha", instrument, now=now)
    assert result.added == 1
    stored = read_all_candles_without_cut(data_path, "alpha")
    assert [str(value) for value in stored.ts] == ["2026-12-19T23:59:00.000000"]


def test_second_identical_import_writes_nothing(
    instrument, source, data_path, file_hashes
):
    row = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    source.write(instrument, 2026, [row])
    first = import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    entries_before = list_entries(data_path, "alpha")
    candles_before = file_hashes(data_path / "candles")
    source_before = source.hashes(instrument)
    second = import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert first.added == 1
    assert second.added == 0
    assert second.corrected == 0
    assert second.months_written == ()
    assert second.total == 1
    assert list_entries(data_path, "alpha") == entries_before
    assert file_hashes(data_path / "candles") == candles_before
    assert source.hashes(instrument) == source_before
    assert len(list((data_path / "candles/alpha").rglob("*.parquet"))) == 1


def test_correction_versions_only_its_month(instrument, source, data_path, file_hashes):
    nov = source.row(datetime(2026, 11, 30, 9, 0), volume=1)
    dec_one = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    dec_two = source.row(datetime(2026, 12, 19, 10, 0), volume=2)
    source.write(instrument, 2026, [nov, dec_one, dec_two])
    import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    corrected_nov = source.row(datetime(2026, 11, 30, 9, 0), volume=7)
    source.write(instrument, 2026, [corrected_nov, dec_one, dec_two])
    source_before = source.hashes(instrument)
    result = import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert result.added == 0
    assert result.corrected == 1
    assert result.months_written == ("2026-11",)
    entries = {entry.month: entry for entry in list_entries(data_path, "alpha")}
    assert entries["2026-11"].version == 2
    assert entries["2026-11"].relative_path == ("candles/alpha/2026-11/v2.parquet")
    assert entries["2026-12"].version == 1
    assert not (data_path / "candles/alpha/2026-11/v1.parquet").exists()
    assert (data_path / "candles/alpha/2026-11/v2.parquet").is_file()
    assert (data_path / "candles/alpha/2026-12/v1.parquet").is_file()
    stored = read_all_candles_without_cut(data_path, "alpha")
    assert stored.volume.tolist() == [7, 1, 2]
    assert source.hashes(instrument) == source_before


def test_correction_in_month_crossing_year(instrument, source, data_path):
    now = datetime(2027, 1, 11, 12, 0, tzinfo=timezone.utc)
    dec = source.row(datetime(2026, 12, 31, 9, 0), volume=1)
    jan = source.row(datetime(2027, 1, 10, 9, 0), volume=2)
    source.write(instrument, 2026, [dec])
    source.write(instrument, 2027, [jan])
    import_candles(data_path, source.root, "alpha", instrument, now=now)
    corrected_dec = source.row(datetime(2026, 12, 31, 9, 0), volume=8)
    source.write(instrument, 2026, [corrected_dec])
    result = import_candles(data_path, source.root, "alpha", instrument, now=now)
    assert result.added == 0
    assert result.corrected == 1
    assert result.months_written == ("2026-12",)
    entries = {entry.month: entry for entry in list_entries(data_path, "alpha")}
    assert entries["2026-12"].version == 2
    assert entries["2027-01"].version == 1
    stored = read_all_candles_without_cut(data_path, "alpha")
    assert stored.volume.tolist() == [8, 2]


def test_read_all_picks_correction_outside_window(instrument, source, data_path):
    now = base_now()
    jan = source.row(datetime(2026, 1, 5, 9, 0), volume=1)
    dec = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    source.write(instrument, 2026, [jan, dec])
    import_candles(data_path, source.root, "alpha", instrument, now=now)
    corrected_jan = source.row(datetime(2026, 1, 5, 9, 0), volume=9)
    source.write(instrument, 2026, [corrected_jan, dec])
    normal = import_candles(data_path, source.root, "alpha", instrument, now=now)
    assert normal.added == 0
    assert normal.corrected == 0
    assert normal.months_written == ()
    entries = {entry.month: entry for entry in list_entries(data_path, "alpha")}
    assert entries["2026-01"].version == 1
    all_result = import_candles(
        data_path, source.root, "alpha", instrument, read_all=True, now=now
    )
    assert all_result.added == 0
    assert all_result.corrected == 1
    assert all_result.months_written == ("2026-01",)
    entries = {entry.month: entry for entry in list_entries(data_path, "alpha")}
    assert entries["2026-01"].version == 2
    stored = read_all_candles_without_cut(data_path, "alpha")
    assert stored.volume.tolist() == [9, 1]
