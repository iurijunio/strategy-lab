import os
import shutil
from dataclasses import replace
from datetime import datetime, timezone

import pytest

import strategy_lab.importing.source as source_module
import strategy_lab.importing.storage as storage_module
from strategy_lab.errors import SlabError
from strategy_lab.importing import import_candles
from strategy_lab.storage.candles.reader import read_all_candles_without_cut
from strategy_lab.storage.candles.catalog import list_entries


def noon(day):
    return datetime(2026, 12, day, 12, 0, tzinfo=timezone.utc)


def write_rows(instrument, source, volume=1, extra=()):
    row = source.row(datetime(2026, 12, 18, 9, 0), volume=volume)
    source.write(instrument, 2026, [row, *extra])


@pytest.mark.parametrize("today", [15, 18])
def test_clock_behind_stored_candles_is_refused(
    instrument, source, data_path, file_hashes, today
):
    write_rows(instrument, source)
    import_candles(data_path, source.root, "alpha", instrument, now=noon(21))
    entries = list_entries(data_path, "alpha")
    files = file_hashes(data_path / "candles")
    write_rows(instrument, source, volume=7)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=noon(today))
    assert caught.value.code == "device_clock_behind"
    assert "2026-12-18" in caught.value.message
    assert list_entries(data_path, "alpha") == entries
    assert file_hashes(data_path / "candles") == files


def test_day_after_last_stored_candle_is_accepted(instrument, source, data_path):
    write_rows(instrument, source)
    import_candles(data_path, source.root, "alpha", instrument, now=noon(21))
    today = source.row(datetime(2026, 12, 19, 9, 0), volume=3)
    write_rows(instrument, source, volume=7, extra=[today])
    result = import_candles(data_path, source.root, "alpha", instrument, now=noon(19))
    assert (result.added, result.corrected) == (0, 1)
    assert read_all_candles_without_cut(data_path, "alpha").volume.tolist() == [7]


def test_clock_refusal_keeps_temp_folder_until_next_import(
    instrument, source, data_path
):
    write_rows(instrument, source)
    import_candles(data_path, source.root, "alpha", instrument, now=noon(21))
    stray = data_path / ".import-tmp-stray"
    stray.mkdir()
    part = stray / "part"
    part.write_bytes(b"x")
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=noon(18))
    assert caught.value.code == "device_clock_behind"
    assert part.read_bytes() == b"x"
    import_candles(data_path, source.root, "alpha", instrument, now=noon(22))
    assert not stray.exists()


def test_clock_uses_instrument_date_not_utc(instrument, source, data_path):
    local = instrument.model_copy(
        update={"timezone": "America/Sao_Paulo", "clock_offset_minutes": 0}
    )
    write_rows(local, source)
    import_candles(data_path, source.root, "alpha", local, now=noon(21))
    refused = datetime(2026, 12, 19, 1, 0, tzinfo=timezone.utc)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", local, now=refused)
    assert caught.value.code == "device_clock_behind"
    accepted = datetime(2026, 12, 19, 3, 0, tzinfo=timezone.utc)
    result = import_candles(data_path, source.root, "alpha", local, now=accepted)
    assert (result.added, result.corrected) == (0, 0)


def change_time(folder, path):
    info = path.stat()
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 5_000_000_000))


def replace_folder(folder, path):
    away = folder.with_name("away")
    folder.rename(away)
    shutil.copytree(away, folder)


@pytest.mark.parametrize("change", [change_time, replace_folder])
def test_same_content_but_other_file_or_folder_is_busy(
    instrument, source, data_path, monkeypatch, change
):
    write_rows(instrument, source)
    original_copy = source_module.copy_file

    def tamper(src, dst):
        original_copy(src, dst)
        change(source.folder(instrument), src)

    monkeypatch.setattr(source_module, "copy_file", tamper)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=noon(21))
    assert caught.value.code == "source_busy"
    assert list_entries(data_path, "alpha") == []


def test_written_month_that_reads_back_different_is_refused(
    instrument, source, data_path, monkeypatch
):
    write_rows(instrument, source)
    original_read = storage_module.read_stored

    def altered(path):
        candles = original_read(path)
        return replace(candles, volume=candles.volume + 1)

    monkeypatch.setattr(storage_module, "read_stored", altered)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=noon(21))
    assert caught.value.code == "candles_corrupted"
    assert list_entries(data_path, "alpha") == []


def test_window_starts_on_the_first_day_of_the_month(instrument, source, data_path):
    december = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    early = source.row(datetime(2026, 11, 5, 9, 0), volume=1)
    source.write(instrument, 2026, [early, december])
    import_candles(data_path, source.root, "alpha", instrument, now=noon(21))
    early = source.row(datetime(2026, 11, 5, 9, 0), volume=8)
    source.write(instrument, 2026, [early, december])
    result = import_candles(data_path, source.root, "alpha", instrument, now=noon(21))
    assert result.corrected == 1
    assert result.months_written == ("2026-11",)
