from datetime import datetime

import numpy as np
import pytest

from candle_support import build_candles, signature_ref, store_month, three_months
from strategy_lab.errors import SlabError
from strategy_lab.storage.candles.catalog import list_entries
from strategy_lab.storage.candles.pins import (
    combined_signature,
    pin_task_candles,
    read_task_candles,
)
from strategy_lab.storage.candles.reader import read_candles_before
from strategy_lab.storage.queue.candle_files import list_task_candle_files
from strategy_lab.storage.queue.tasks import create_task, get_task
from trading_core.candles.model import Candles
from trading_core.candles.stored import write_stored


def test_combined_signature_is_sorted_separated_and_literal():
    first = signature_ref("2026-11", "aa")
    second = signature_ref("2026-12", "bb")
    expected = "8e2fd0f99aac719ba6ef8d73254c28b8614d33b91fff86ae4972f80359132da7"
    assert combined_signature([first, second]) == expected
    assert combined_signature([second, first]) == expected
    colliding_a = signature_ref("2026-1", "1aa")
    colliding_b = signature_ref("2026-11", "aa")
    assert combined_signature([colliding_a]) != combined_signature([colliding_b])


def test_read_pinned_candles_after_catalog_moves(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    jan, feb, mar = three_months(tmp_path)
    pinned = pin_task_candles(tmp_path, task.id, 6)
    cut = pinned.cut
    assert cut == datetime(2025, 9, 18)
    corrected = build_candles(datetime(2025, 1, 10, 9, 0), shift=500)
    store_month(
        tmp_path,
        "2025-01",
        corrected,
        version=2,
        price_scale=1,
        timezone="UTC",
        clock_offset_minutes=60,
    )
    loaded = read_task_candles(tmp_path, task.id)
    assert loaded.task_id == task.id
    assert loaded.instrument == "alpha"
    assert loaded.signature == pinned.signature
    assert loaded.cut == cut
    assert loaded.price_scale == 100
    assert loaded.timezone == "America/Sao_Paulo"
    assert loaded.clock_offset_minutes == -180
    assert loaded.candles == jan.concat(feb)
    assert loaded.candles != mar
    current = read_candles_before(tmp_path, "alpha", cut)
    assert current == corrected.concat(feb)


def test_read_pinned_refuses_missing_task_or_task_without_pins(tmp_path):
    with pytest.raises(SlabError) as caught:
        read_task_candles(tmp_path, 999)
    assert caught.value.code == "task_not_found"
    assert caught.value.hint
    task = create_task(tmp_path, "search", "strategy", "alpha")
    three_months(tmp_path)
    with pytest.raises(SlabError) as caught:
        read_task_candles(tmp_path, task.id)
    assert caught.value.code == "candles_not_found"
    assert caught.value.hint


@pytest.mark.parametrize("damage", ["missing", "truncated", "altered"])
def test_read_pinned_refuses_damaged_pinned_file(tmp_path, damage):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    three_months(tmp_path)
    pinned = pin_task_candles(tmp_path, task.id, 6)
    pins = list_task_candle_files(tmp_path, task.id)
    target = tmp_path / pins[0].relative_path
    if damage == "missing":
        target.unlink()
    elif damage == "truncated":
        target.write_bytes(b"damaged")
    else:
        original = build_candles(datetime(2025, 1, 10, 9, 0))
        altered = Candles(
            ts=original.ts.copy(),
            open=original.open.copy(),
            high=original.high.copy(),
            low=original.low.copy(),
            close=original.close + 1,
            volume=original.volume.copy(),
        )
        target.unlink()
        write_stored(target, altered)
    with pytest.raises(SlabError) as caught:
        read_task_candles(tmp_path, task.id)
    assert caught.value.code == "candles_corrupted"
    assert caught.value.file == pins[0].relative_path
    assert caught.value.hint
    assert get_task(tmp_path, task.id).candle_signature == pinned.signature


def test_read_pinned_ignores_newer_catalog_month_and_uses_task_cut(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    jan, feb, mar = three_months(tmp_path)
    pinned = pin_task_candles(tmp_path, task.id, 6)
    later = build_candles(datetime(2026, 6, 10, 9, 0))
    store_month(tmp_path, "2026-06", later)
    loaded = read_task_candles(tmp_path, task.id)
    assert loaded.cut == pinned.cut == datetime(2025, 9, 18)
    assert loaded.candles == jan.concat(feb)
    assert loaded.signature == pinned.signature


def test_read_pinned_never_returns_holdout_part_of_cut_month(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    spanning = build_candles(datetime(2025, 9, 17, 23, 58), count=4)
    later = build_candles(datetime(2026, 3, 18, 9, 0))
    store_month(tmp_path, "2025-09", spanning)
    store_month(tmp_path, "2026-03", later)
    pinned = pin_task_candles(tmp_path, task.id, 6)
    assert pinned.cut == datetime(2025, 9, 18)
    loaded = read_task_candles(tmp_path, task.id)
    assert loaded.candles == spanning.select(
        spanning.ts < np.datetime64("2025-09-18", "us")
    )
    assert [str(value) for value in loaded.candles.ts] == [
        "2025-09-17T23:58:00.000000",
        "2025-09-17T23:59:00.000000",
    ]


def test_read_pinned_never_opens_holdout_only_file(tmp_path):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    jan, feb, _ = three_months(tmp_path)
    pin_task_candles(tmp_path, task.id, 6)
    holdout = tmp_path / "candles/alpha/2026-03/v1.parquet"
    holdout.write_bytes(b"damaged")
    loaded = read_task_candles(tmp_path, task.id)
    assert loaded.candles == jan.concat(feb)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("price_scale", 1),
        ("timezone", "UTC"),
        ("clock_offset_minutes", 60),
    ],
)
def test_read_pinned_refuses_mixed_settings(tmp_path, field, value):
    task = create_task(tmp_path, "search", "strategy", "alpha")
    jan = build_candles(datetime(2025, 1, 10, 9, 0))
    feb = build_candles(datetime(2025, 2, 10, 9, 0), shift=500)
    mar = build_candles(datetime(2026, 3, 18, 9, 0))
    store_month(tmp_path, "2025-01", jan)
    store_month(tmp_path, "2025-02", feb, **{field: value})
    store_month(tmp_path, "2026-03", mar)
    pin_task_candles(tmp_path, task.id, 6)
    with pytest.raises(SlabError) as caught:
        read_task_candles(tmp_path, task.id)
    assert caught.value.code == "candles_corrupted"
    assert caught.value.hint
    assert list_entries(tmp_path, "alpha")
