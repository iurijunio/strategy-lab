from datetime import datetime, timezone

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.importing import import_candles
from strategy_lab.storage.candles.reader import read_all_candles_without_cut
from strategy_lab.storage.candles.catalog import list_entries
from trading_core.instruments.model import Instrument


def base_now():
    return datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def baseline(instrument, source, data_path):
    row = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    source.write(instrument, 2026, [row])
    return import_candles(data_path, source.root, "alpha", instrument, now=base_now())


@pytest.mark.parametrize("suffix", [".novo", ".velho"])
def test_sibling_folder_marks_source_busy(instrument, source, data_path, suffix):
    (source.root / f"{instrument.source_folder}{suffix}").mkdir(parents=True)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert caught.value.code == "source_busy"
    assert caught.value.hint
    assert not (data_path / "candles").exists()


@pytest.mark.parametrize(
    "mode", ["root_missing", "folder_missing", "no_files", "empty_year"]
)
def test_source_not_found(instrument, source, data_path, mode):
    if mode == "folder_missing":
        source.root.mkdir(parents=True)
    if mode == "no_files":
        source.folder(instrument).mkdir(parents=True)
    if mode == "empty_year":
        (source.folder(instrument) / "year=2026").mkdir(parents=True)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert caught.value.code == "source_not_found"
    assert caught.value.hint
    assert not (data_path / "candles").exists()


def test_first_import_without_candles_in_window_is_invalid(
    instrument, source, data_path
):
    rows = [
        source.row(datetime(2026, 12, 21, 0, 0)),
        source.row(datetime(2026, 12, 21, 12, 0)),
    ]
    source.write(instrument, 2026, rows)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert caught.value.code == "source_invalid"
    assert caught.value.hint
    assert list_entries(data_path, "alpha") == []


@pytest.mark.parametrize(
    "kind",
    [
        "null_field",
        "repeated_ts",
        "not_full_minute",
        "price_not_positive",
        "price_not_on_tick",
        "inconsistent_high_low",
        "negative_volume",
        "wrong_symbol",
    ],
)
def test_invalid_source_kind_leaves_stored_unchanged(
    instrument, source, data_path, file_hashes, kind
):
    base_ts = datetime(2026, 12, 18, 9, 0)
    base = source.row(base_ts, volume=1)
    source.write(instrument, 2026, [base])
    import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    entries_before = list_entries(data_path, "alpha")
    candles_before = file_hashes(data_path / "candles")
    ts = datetime(2026, 12, 19, 9, 0)
    if kind == "null_field":
        rows = [base, source.row(ts, high=None)]
    elif kind == "repeated_ts":
        rows = [base, source.row(base_ts, volume=2)]
    elif kind == "not_full_minute":
        rows = [base, source.row(ts.replace(second=30))]
    elif kind == "price_not_positive":
        rows = [base, source.row(ts, open_=0)]
    elif kind == "price_not_on_tick":
        rows = [base, source.row(ts, open_=10010, high=10050, low=10000)]
    elif kind == "inconsistent_high_low":
        rows = [base, source.row(ts, high=9975, low=10025)]
    elif kind == "negative_volume":
        rows = [base, source.row(ts, volume=-1)]
    else:
        rows = [base, source.row(ts, symbol="OTHER_X")]
    source.write(instrument, 2026, rows)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    error = caught.value
    assert error.code == "source_invalid"
    assert kind in error.message
    assert "ts=" in error.message
    assert error.hint
    assert list_entries(data_path, "alpha") == entries_before
    assert file_hashes(data_path / "candles") == candles_before
    stored = read_all_candles_without_cut(data_path, "alpha")
    assert stored.volume.tolist() == [1]


def test_corrupt_source_file_is_invalid(instrument, source, data_path, file_hashes):
    baseline(instrument, source, data_path)
    entries_before = list_entries(data_path, "alpha")
    candles_before = file_hashes(data_path / "candles")
    source.path(instrument, 2026).write_bytes(b"not parquet")
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert caught.value.code == "source_invalid"
    assert caught.value.hint
    assert list_entries(data_path, "alpha") == entries_before
    assert file_hashes(data_path / "candles") == candles_before


@pytest.mark.parametrize(
    "overrides",
    [
        {"price_scale": 200, "tick_size": 0.5},
        {"timezone": "America/Sao_Paulo"},
        {"clock_offset_minutes": 360},
    ],
)
def test_catalog_settings_mismatch_is_refused(
    instrument, source, data_path, file_hashes, overrides
):
    baseline(instrument, source, data_path)
    entries_before = list_entries(data_path, "alpha")
    candles_before = file_hashes(data_path / "candles")
    source_before = source.hashes(instrument)
    changed = Instrument(**{**instrument.model_dump(), **overrides})
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", changed, now=base_now())
    error = caught.value
    assert error.code == "source_invalid"
    assert "delete" in error.hint.lower()
    assert "import" in error.hint.lower()
    assert list_entries(data_path, "alpha") == entries_before
    assert file_hashes(data_path / "candles") == candles_before
    assert source.hashes(instrument) == source_before


def test_missing_stored_candle_is_refused(instrument, source, data_path, file_hashes):
    first = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    second = source.row(datetime(2026, 12, 18, 9, 1), volume=2)
    source.write(instrument, 2026, [first, second])
    import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    entries_before = list_entries(data_path, "alpha")
    candles_before = file_hashes(data_path / "candles")
    source.write(instrument, 2026, [first])
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    error = caught.value
    assert error.code == "source_missing_candles"
    assert "1" in error.message
    assert "2026-12-18T09:01:00" in error.message
    assert error.hint
    assert list_entries(data_path, "alpha") == entries_before
    assert file_hashes(data_path / "candles") == candles_before


def test_missing_whole_month_shows_five_examples(
    instrument, source, data_path, file_hashes
):
    nov = [
        source.row(
            datetime(2026, 11, 30, 9, 0).replace(minute=index),
            volume=index + 1,
        )
        for index in range(7)
    ]
    dec = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    source.write(instrument, 2026, [*nov, dec])
    import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    entries_before = list_entries(data_path, "alpha")
    candles_before = file_hashes(data_path / "candles")
    source.write(instrument, 2026, [dec])
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    error = caught.value
    assert error.code == "source_missing_candles"
    assert "7" in error.message
    assert error.message.count("2026-11-30T") == 5
    assert list_entries(data_path, "alpha") == entries_before
    assert file_hashes(data_path / "candles") == candles_before


def test_years_before_window_are_not_copied(instrument, source, data_path, file_hashes):
    baseline(instrument, source, data_path)
    entries_before = list_entries(data_path, "alpha")
    candles_before = file_hashes(data_path / "candles")
    source.write(instrument, 2025, [source.row(datetime(2025, 12, 19, 9, 0))])
    source.path(instrument, 2025).write_bytes(b"broken")
    result = import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert result.added == 0
    assert result.corrected == 0
    assert result.months_written == ()
    assert list_entries(data_path, "alpha") == entries_before
    assert file_hashes(data_path / "candles") == candles_before
    with pytest.raises(SlabError) as caught:
        import_candles(
            data_path,
            source.root,
            "alpha",
            instrument,
            read_all=True,
            now=base_now(),
        )
    assert caught.value.code == "source_invalid"
