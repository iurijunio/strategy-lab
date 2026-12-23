from datetime import datetime

import numpy as np

from pinned_support import NOW
from round_support import (
    probe_candles,
    probe_instrument,
    probe_round,
    probe_strategy,
    search_with,
)
from strategy_lab.importing import import_candles
from strategy_lab.mining.evaluation.prepared import prepare_round
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from strategy_lab.mining.search.search_round import run_round
from strategy_lab.storage.candles.pins import pin_task_candles, read_task_candles
from strategy_lab.storage.queue.tasks import create_task


def probe_rows():
    candles = probe_candles()
    rows = []
    for index in range(len(candles)):
        stamp = candles.ts[index].astype("datetime64[us]").astype(datetime)
        rows.append(
            (
                "PROBE",
                stamp,
                int(candles.open[index]),
                int(candles.high[index]),
                int(candles.low[index]),
                int(candles.close[index]),
                int(candles.volume[index]),
            )
        )
    rows.append(("PROBE", datetime(2026, 4, 10, 9, 0), 100, 101, 99, 100, 1))
    return rows


def prepare_probe(candles):
    return prepare_round(
        candles,
        probe_strategy(),
        probe_round(),
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=600,
        forced_close_time=600,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=SignalCache(0),
    )


def round_fields(result):
    names = (
        "round_key",
        "end_reason",
        "tests",
        "discarded_tests",
        "best_score",
        "sharpe_count",
        "sharpe_mean",
        "sharpe_variance",
        "sharpe_best",
        "regions_evaluated",
        "tests_with_good_region",
        "good_region_count",
        "stored_region_count",
        "last_find_test",
        "find_count",
        "tests_without_new",
        "occupied_cells",
        "total_cells",
        "batches",
    )
    return {name: getattr(result, name) for name in names}


def chunk_names(chunks):
    if not chunks:
        return []
    names = (
        "genes",
        "start",
        "end",
        "close",
        "weekday_mask",
        "trades",
        "net",
        "drawdown",
        "fr",
        "weekday_trades",
        "weekday_net",
    )
    return [
        np.concatenate([getattr(chunk, name) for chunk in chunks]) for name in names
    ]


def test_real_round_on_pinned_candles_same_before_and_after_import(
    source, data_path, tmp_path
):
    instrument = probe_instrument()
    rows = probe_rows()
    source.write(instrument, 2026, rows)
    import_candles(data_path, source.root, "probe", instrument, now=NOW)
    task = create_task(data_path, "search", "strategy", "probe")
    pinned = pin_task_candles(data_path, task.id, instrument.holdout_months)
    assert pinned.cut == datetime(2026, 3, 10)
    before = read_task_candles(data_path, task.id)
    assert before.candles == probe_candles()
    search = search_with(
        tmp_path,
        max_tests_per_round=30,
        max_tests_without_new=0,
        batch_size=10,
    )
    chunks_before = []
    result_before = run_round(
        prepare_probe(before.candles),
        search,
        cores=1,
        on_good_regions=chunks_before.append,
    )
    corrected = list(rows)
    first = corrected[0]
    corrected[0] = (*first[:6], 5)
    source.write(instrument, 2026, corrected)
    imported = import_candles(data_path, source.root, "probe", instrument, now=NOW)
    assert imported.corrected == 1
    assert imported.months_written == ("2026-03",)
    assert (data_path / "candles/probe/2026-03/v1.parquet").is_file()
    assert (data_path / "candles/probe/2026-03/v2.parquet").is_file()
    after = read_task_candles(data_path, task.id)
    assert after.candles == before.candles
    assert after.signature == pinned.signature
    assert after.cut == pinned.cut
    chunks_after = []
    result_after = run_round(
        prepare_probe(after.candles),
        search,
        cores=1,
        on_good_regions=chunks_after.append,
    )
    assert round_fields(result_after) == round_fields(result_before)
    assert len(chunks_after) == len(chunks_before)
    for left, right in zip(chunk_names(chunks_before), chunk_names(chunks_after)):
        if left.dtype.kind == "f":
            assert np.array_equal(left, right, equal_nan=True)
        else:
            assert np.array_equal(left, right)
