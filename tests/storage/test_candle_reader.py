from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from strategy_lab.errors import SlabError
from strategy_lab.storage.candles.reader import (
    CANDLE_FORMAT_VERSION,
    holdout_cut_for,
    read_all_candles_without_cut,
    read_candles_before,
)
from strategy_lab.storage.candles.catalog import CatalogEntry, list_entries, replace_months
from trading_core.candles.model import Candles, empty_candles
from trading_core.candles.signature import signature
from trading_core.candles.stored import write_stored

INSTRUMENT = "alpha"


def build_candles(start, count=3, shift=0):
    ts = (
        np.datetime64(start, "us") + np.arange(count) * np.timedelta64(1, "m")
    ).astype("datetime64[us]")
    values = np.arange(count, dtype=np.int64) + shift
    return Candles(
        ts=ts,
        open=10000 + values,
        high=10100 + values,
        low=9900 + values,
        close=10050 + values,
        volume=10 + values,
    )


def micros(value):
    return int(np.datetime64(value, "us").astype("int64"))


def store_month(data_path, month, candles, version=1, **overrides):
    relative = f"candles/{INSTRUMENT}/{month}/v{version}.parquet"
    target = data_path / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    write_stored(target, candles)
    entry = CatalogEntry(
        instrument=INSTRUMENT,
        month=month,
        version=version,
        relative_path=relative,
        candle_format_version=CANDLE_FORMAT_VERSION,
        signature=signature(candles),
        candle_count=len(candles),
        first_ts=micros(candles.ts[0]),
        last_ts=micros(candles.ts[-1]),
        price_scale=1,
        timezone="America/Sao_Paulo",
        clock_offset_minutes=0,
        origin="source",
        imported_at="2026-01-01T00:00:00+00:00",
    )
    entry = replace(entry, **overrides)
    replace_months(data_path, INSTRUMENT, [entry])
    return entry


def replace_file(path, candles):
    path.unlink()
    write_stored(path, candles)


def test_read_before_filters_by_cut_and_skips_later_months(tmp_path):
    jan = build_candles(datetime(2026, 1, 10, 9, 0))
    feb = build_candles(datetime(2026, 2, 10, 9, 0))
    mar = build_candles(datetime(2026, 3, 10, 9, 0))
    store_month(tmp_path, "2026-01", jan)
    store_month(tmp_path, "2026-02", feb)
    store_month(tmp_path, "2026-03", mar)
    cut = datetime(2026, 2, 10, 9, 1)
    expected = jan.concat(feb.select(feb.ts < np.datetime64(cut, "us")))
    assert read_candles_before(tmp_path, INSTRUMENT, cut) == expected
    assert len(read_all_candles_without_cut(tmp_path, INSTRUMENT)) == 9


def test_cut_is_mandatory_and_must_be_naive(tmp_path):
    store_month(tmp_path, "2026-01", build_candles(datetime(2026, 1, 10, 9, 0)))
    with pytest.raises(TypeError):
        read_candles_before(tmp_path, INSTRUMENT)
    with pytest.raises(TypeError):
        read_candles_before(tmp_path, INSTRUMENT, None)
    with pytest.raises(ValueError):
        read_candles_before(
            tmp_path,
            INSTRUMENT,
            datetime(2026, 2, 10, 9, 0, tzinfo=timezone.utc),
        )
    assert len(read_all_candles_without_cut(tmp_path, INSTRUMENT)) == 3


def test_missing_catalog_rows_is_candles_not_found(tmp_path):
    cut = datetime(2026, 2, 10)
    for call in (
        lambda: read_candles_before(tmp_path, INSTRUMENT, cut),
        lambda: read_all_candles_without_cut(tmp_path, INSTRUMENT),
        lambda: holdout_cut_for(tmp_path, INSTRUMENT, 6),
    ):
        with pytest.raises(SlabError) as caught:
            call()
        assert caught.value.code == "candles_not_found"
        assert caught.value.hint


def test_holdout_cut_for_uses_last_stored_day(tmp_path):
    early = build_candles(datetime(2026, 1, 2, 9, 0))
    last = build_candles(datetime(2026, 12, 18, 23, 58), count=2)
    store_month(tmp_path, "2026-01", early)
    store_month(tmp_path, "2026-12", last)
    assert holdout_cut_for(tmp_path, INSTRUMENT, 6) == datetime(2026, 6, 18)


def test_holdout_cut_unavailable_when_history_is_short(tmp_path):
    store_month(
        tmp_path,
        "2026-12",
        build_candles(datetime(2026, 12, 18, 9, 0)),
    )
    with pytest.raises(SlabError) as caught:
        holdout_cut_for(tmp_path, INSTRUMENT, 6)
    assert caught.value.code == "holdout_unavailable"
    assert caught.value.hint


def test_holdout_cut_needs_a_candle_before_it(tmp_path):
    cut = datetime(2026, 6, 18)
    store_month(tmp_path, "2026-12", build_candles(datetime(2026, 12, 18, 9, 0)))
    store_month(tmp_path, "2026-06", build_candles(cut))
    with pytest.raises(SlabError) as caught:
        holdout_cut_for(tmp_path, INSTRUMENT, 6)
    assert caught.value.code == "holdout_unavailable"
    earlier = build_candles(cut - timedelta(minutes=1))
    store_month(tmp_path, "2026-06", earlier, version=2)
    assert holdout_cut_for(tmp_path, INSTRUMENT, 6) == cut


@pytest.mark.parametrize("months", [30000, 10**30])
def test_holdout_cut_out_of_calendar_is_unavailable(tmp_path, months):
    store_month(tmp_path, "2026-12", build_candles(datetime(2026, 12, 18, 9, 0)))
    with pytest.raises(SlabError) as caught:
        holdout_cut_for(tmp_path, INSTRUMENT, months)
    assert caught.value.code == "holdout_unavailable"


@pytest.mark.parametrize(
    "change",
    [
        {"signature": "wrong"},
        {"candle_count": 4},
        {"first_ts": 1},
        {"last_ts": 1},
        {"candle_format_version": CANDLE_FORMAT_VERSION + 1},
    ],
)
def test_catalog_mismatch_is_refused(tmp_path, change):
    candles = build_candles(datetime(2026, 1, 10, 9, 0))
    entry = store_month(tmp_path, "2026-01", candles)
    replace_months(tmp_path, INSTRUMENT, [replace(entry, **change)])
    with pytest.raises(SlabError) as caught:
        read_all_candles_without_cut(tmp_path, INSTRUMENT)
    error = caught.value
    assert error.code == "candles_corrupted"
    assert error.file == entry.relative_path
    assert entry.relative_path in error.message
    assert error.hint


def test_missing_and_unreadable_stored_file_are_corrupted(tmp_path):
    candles = build_candles(datetime(2026, 1, 10, 9, 0))
    entry = store_month(tmp_path, "2026-01", candles)
    path = tmp_path / entry.relative_path
    path.write_bytes(b"not parquet")
    with pytest.raises(SlabError) as caught:
        read_candles_before(tmp_path, INSTRUMENT, datetime(2026, 2, 1))
    assert caught.value.code == "candles_corrupted"
    assert caught.value.file == entry.relative_path
    path.unlink()
    with pytest.raises(SlabError) as caught:
        read_all_candles_without_cut(tmp_path, INSTRUMENT)
    assert caught.value.code == "candles_corrupted"
    assert caught.value.file == entry.relative_path


def test_altered_candle_in_read_month_is_refused(tmp_path):
    candles = build_candles(datetime(2026, 1, 10, 9, 0))
    entry = store_month(tmp_path, "2026-01", candles)
    altered = Candles(
        ts=candles.ts.copy(),
        open=candles.open.copy(),
        high=candles.high.copy(),
        low=candles.low.copy(),
        close=candles.close + 1,
        volume=candles.volume.copy(),
    )
    replace_file(tmp_path / entry.relative_path, altered)
    with pytest.raises(SlabError) as caught:
        read_candles_before(tmp_path, INSTRUMENT, datetime(2026, 2, 1))
    assert caught.value.code == "candles_corrupted"
    assert caught.value.file == entry.relative_path


def test_replacing_later_month_does_not_change_mining_read(tmp_path):
    jan = build_candles(datetime(2026, 1, 10, 9, 0))
    feb = build_candles(datetime(2026, 2, 10, 9, 0))
    mar = build_candles(datetime(2026, 3, 10, 9, 0))
    store_month(tmp_path, "2026-01", jan)
    store_month(tmp_path, "2026-02", feb)
    old_entry = store_month(tmp_path, "2026-03", mar)
    cut = datetime(2026, 2, 15)
    before_read = read_candles_before(tmp_path, INSTRUMENT, cut)
    replacement = build_candles(datetime(2026, 3, 10, 9, 0), shift=500)
    replace_file(tmp_path / old_entry.relative_path, replacement)
    replace_months(
        tmp_path,
        INSTRUMENT,
        [replace(old_entry, signature=signature(replacement))],
    )
    assert read_candles_before(tmp_path, INSTRUMENT, cut) == before_read
    assert read_all_candles_without_cut(tmp_path, INSTRUMENT) != before_read


def test_replacing_holdout_part_of_cut_month_does_not_change_mining_read(tmp_path):
    month = build_candles(datetime(2026, 2, 10, 9, 0), count=6)
    entry = store_month(tmp_path, "2026-02", month)
    cut = datetime(2026, 2, 10, 9, 3)
    before_read = read_candles_before(tmp_path, INSTRUMENT, cut)
    changed = Candles(
        ts=month.ts.copy(),
        open=month.open.copy(),
        high=month.high.copy(),
        low=month.low.copy(),
        close=month.close.copy(),
        volume=month.volume.copy(),
    )
    changed.close[5] += 500
    changed.high[5] += 500
    new_entry = store_month(tmp_path, "2026-02", changed, version=2)
    assert read_candles_before(tmp_path, INSTRUMENT, cut) == before_read
    assert len(read_all_candles_without_cut(tmp_path, INSTRUMENT)) == 6
    assert new_entry.version == 2


def test_damaged_holdout_only_month_is_not_opened(tmp_path):
    jan = build_candles(datetime(2026, 1, 10, 9, 0))
    mar = build_candles(datetime(2026, 3, 10, 9, 0))
    store_month(tmp_path, "2026-01", jan)
    holdout_entry = store_month(tmp_path, "2026-03", mar)
    (tmp_path / holdout_entry.relative_path).write_bytes(b"damaged")
    cut = datetime(2026, 2, 15)
    assert read_candles_before(tmp_path, INSTRUMENT, cut) == jan
    with pytest.raises(SlabError) as caught:
        read_all_candles_without_cut(tmp_path, INSTRUMENT)
    assert caught.value.code == "candles_corrupted"


def test_empty_before_cut_returns_empty_candles(tmp_path):
    store_month(tmp_path, "2026-03", build_candles(datetime(2026, 3, 10, 9, 0)))
    result = read_candles_before(tmp_path, INSTRUMENT, datetime(2026, 2, 1))
    assert result == empty_candles()
