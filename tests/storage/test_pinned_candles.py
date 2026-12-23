from dataclasses import replace
from datetime import datetime

import pytest

from candle_support import (
    build_candles,
    signature_ref,
    store_month,
    three_months,
)
from strategy_lab.errors import SlabError
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.candles.catalog import list_entries
from strategy_lab.storage.candles.pins import pin_task_candles
from strategy_lab.storage.queue.candle_files import (
    list_task_candle_files,
    pin_candle_files,
)
from strategy_lab.storage.queue.tasks import (
    create_task,
    delete_task,
    get_task,
    update_task,
)


def test_pin_stores_current_files_signature_and_cut(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    three_months(tmp_path)
    pinned = pin_task_candles(tmp_path, task.id, 6)
    assert pinned.task_id == task.id
    assert pinned.instrument == "alpha"
    assert pinned.cut == datetime(2025, 9, 18)
    stored = get_task(tmp_path, task.id)
    assert stored.candle_signature == pinned.signature
    assert stored.holdout_cut == "2025-09-18T00:00:00"
    pins = list_task_candle_files(tmp_path, task.id)
    assert [item.month for item in pins] == ["2025-01", "2025-02", "2026-03"]
    stored_entries = {entry.month: entry for entry in list_entries(tmp_path, "alpha")}
    for item in pins:
        entry = stored_entries[item.month]
        assert item.version == entry.version
        assert item.relative_path == entry.relative_path
        assert item.signature == entry.signature
        assert item.candle_format_version == entry.candle_format_version
        assert item.candle_count == entry.candle_count
        assert item.first_ts == entry.first_ts
        assert item.last_ts == entry.last_ts
        assert item.price_scale == entry.price_scale
        assert item.timezone == entry.timezone
        assert item.clock_offset_minutes == entry.clock_offset_minutes
    other = create_task(tmp_path, "search", "strategy", "alpha")
    again = pin_task_candles(tmp_path, other.id, 6)
    assert again.signature == pinned.signature
    assert again.cut == pinned.cut


def test_pin_missing_task_or_candles_refuses_without_pinning(tmp_path):
    with pytest.raises(SlabError) as caught:
        pin_task_candles(tmp_path, 999, 6)
    assert caught.value.code == "task_not_found"
    assert caught.value.hint
    task = create_task(tmp_path, "search", "strategy", "alpha")
    with pytest.raises(SlabError) as caught:
        pin_task_candles(tmp_path, task.id, 6)
    assert caught.value.code == "candles_not_found"
    assert caught.value.hint
    assert list_task_candle_files(tmp_path, task.id) == []
    stored = get_task(tmp_path, task.id)
    assert stored.candle_signature is None
    assert stored.holdout_cut is None


def test_pin_short_history_refuses_without_pinning(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    store_month(tmp_path, "2026-03", build_candles(datetime(2026, 3, 18, 9, 0)))
    with pytest.raises(SlabError) as caught:
        pin_task_candles(tmp_path, task.id, 6)
    assert caught.value.code == "holdout_unavailable"
    assert list_task_candle_files(tmp_path, task.id) == []
    stored = get_task(tmp_path, task.id)
    assert stored.candle_signature is None
    assert stored.holdout_cut is None


def test_pin_is_idempotent_and_keeps_first_pin_after_catalog_change(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    three_months(tmp_path)
    first = pin_task_candles(tmp_path, task.id, 6)
    pins_before = list_task_candle_files(tmp_path, task.id)
    corrected = build_candles(datetime(2025, 1, 10, 9, 0), shift=500)
    store_month(tmp_path, "2025-01", corrected, version=2)
    second = pin_task_candles(tmp_path, task.id, 6)
    assert second == first
    assert list_task_candle_files(tmp_path, task.id) == pins_before
    stored = get_task(tmp_path, task.id)
    assert stored.candle_signature == first.signature
    assert stored.holdout_cut == "2025-09-18T00:00:00"


def test_repeat_pin_with_other_holdout_months_keeps_first_cut(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    three_months(tmp_path)
    first = pin_task_candles(tmp_path, task.id, 6)
    second = pin_task_candles(tmp_path, task.id, 2)
    assert first.cut == datetime(2025, 9, 18)
    assert second == first
    stored = get_task(tmp_path, task.id)
    assert stored.holdout_cut == "2025-09-18T00:00:00"
    assert stored.candle_signature == first.signature


def test_repeat_pin_heals_missing_task_signature_and_cut(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    three_months(tmp_path)
    first = pin_task_candles(tmp_path, task.id, 6)
    pins_before = list_task_candle_files(tmp_path, task.id)
    update_task(tmp_path, task.id, candle_signature=None, holdout_cut=None)
    stored = get_task(tmp_path, task.id)
    assert stored.candle_signature is None
    assert stored.holdout_cut is None
    healed = pin_task_candles(tmp_path, task.id, 6)
    assert healed == first
    assert list_task_candle_files(tmp_path, task.id) == pins_before
    stored = get_task(tmp_path, task.id)
    assert stored.candle_signature == first.signature
    assert stored.holdout_cut == "2025-09-18T00:00:00"


def test_pin_uses_the_task_instrument(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "beta")
    store_month(
        tmp_path,
        "2025-01",
        build_candles(datetime(2025, 1, 10, 9, 0)),
        instrument="alpha",
    )
    with pytest.raises(SlabError) as caught:
        pin_task_candles(tmp_path, task.id, 6)
    assert caught.value.code == "candles_not_found"
    jan = build_candles(datetime(2025, 1, 10, 9, 0))
    feb = build_candles(datetime(2025, 2, 10, 9, 0))
    mar = build_candles(datetime(2026, 3, 18, 9, 0))
    store_month(tmp_path, "2025-01", jan, instrument="beta")
    store_month(tmp_path, "2025-02", feb, instrument="beta")
    store_month(tmp_path, "2026-03", mar, instrument="beta")
    pinned = pin_task_candles(tmp_path, task.id, 6)
    assert pinned.instrument == "beta"
    pins = list_task_candle_files(tmp_path, task.id)
    assert {item.instrument for item in pins} == {"beta"}
    assert {item.month for item in pins} == {"2025-01", "2025-02", "2026-03"}


def test_pin_refuses_existing_pins_from_another_instrument(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    three_months(tmp_path)
    foreign = replace(signature_ref("2025-01", "sig1"), instrument="beta")
    pin_candle_files(tmp_path, task.id, [foreign])
    with pytest.raises(ValueError):
        pin_task_candles(tmp_path, task.id, 6)
    stored = get_task(tmp_path, task.id)
    assert stored.candle_signature is None
    assert stored.holdout_cut is None
    assert list_task_candle_files(tmp_path, task.id) == [foreign]


def test_pin_refused_while_import_lock_is_held(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    three_months(tmp_path)
    with file_lock(tmp_path / "import.lock"):
        with pytest.raises(SlabError) as caught:
            pin_task_candles(tmp_path, task.id, 6)
    assert caught.value.code == "import_running"
    assert list_task_candle_files(tmp_path, task.id) == []
    stored = get_task(tmp_path, task.id)
    assert stored.candle_signature is None
    assert stored.holdout_cut is None


def test_deleted_task_releases_pins(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    three_months(tmp_path)
    pinned = pin_task_candles(tmp_path, task.id, 6)
    assert pinned.signature
    assert delete_task(tmp_path, task.id) is True
    assert list_task_candle_files(tmp_path, task.id) == []
    assert all(
        (tmp_path / path).is_file()
        for path in (
            "candles/alpha/2025-01/v1.parquet",
            "candles/alpha/2025-02/v1.parquet",
            "candles/alpha/2026-03/v1.parquet",
        )
    )
