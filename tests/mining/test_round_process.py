import json
import os
import shutil
import subprocess
import sys
from itertools import product
from types import SimpleNamespace

import numpy as np
import pytest

from strategy_lab.config.paths import project_root
from strategy_lab.mining.search import search_round
from strategy_lab.mining.search.cells import CellLayout
from strategy_lab.mining.evaluation.evaluation import daily_sharpe, evaluate_test
from strategy_lab.mining.search.round_result import (
    END_EVERY_COMBINATION,
    END_LIMIT,
    GoodRegionChunk,
)
from pathlib import Path

from round_support import make_prepared, search_with

CHUNK_FIELDS = (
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


def flatten_chunks(chunks):
    if not chunks:
        return None
    return GoodRegionChunk(
        **{
            name: np.concatenate([getattr(chunk, name) for chunk in chunks])
            for name in CHUNK_FIELDS
        }
    )


def good_from_result(positions, result, min_trades, min_fr):
    if result.discarded or result.regions is None:
        return None, 0
    regions = result.regions
    mask = (
        regions.computed
        & np.isfinite(regions.fr)
        & (regions.fr >= min_fr)
        & (regions.trades >= min_trades)
    )
    pairs, groups = np.nonzero(mask)
    if pairs.size == 0:
        return None, 0
    start = result.best.start
    chosen = {}
    for index in range(pairs.size):
        group = int(groups[index])
        key = (
            -float(regions.fr[pairs[index], group]),
            -int(regions.trades[pairs[index], group]),
            int(regions.pair_end[pairs[index]]),
            int(regions.pair_close[pairs[index]]),
        )
        if group not in chosen or key < chosen[group][0]:
            chosen[group] = (key, index)
    keep = sorted(item[1] for item in chosen.values())
    pairs = pairs[keep]
    groups = groups[keep]
    return {
        "genes": np.repeat(np.asarray([positions], dtype=np.int64), pairs.size, axis=0),
        "start": np.full(pairs.size, start, dtype=np.int64),
        "end": regions.pair_end[pairs],
        "close": regions.pair_close[pairs],
        "trades": regions.trades[pairs, groups],
        "net": regions.net[pairs, groups],
        "drawdown": regions.drawdown[pairs, groups],
        "fr": regions.fr[pairs, groups],
        "weekday_trades": regions.weekday_trades[pairs],
        "weekday_net": regions.weekday_net[pairs],
    }, int(mask.sum())


def test_real_stats_match_direct_and_stopped_good_rows_are_prefix(
    tmp_path, monkeypatch
):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=100,
        max_tests_without_new=0,
        batch_size=7,
        good_region_min_trades=1,
        good_region_min_fr=0.0001,
    )
    original = evaluate_test
    calls = []

    def spy(prepared_arg, positions):
        calls.append(positions)
        return original(prepared_arg, positions)

    monkeypatch.setattr(search_round, "evaluate_test", spy)
    chunks = []
    result = search_round.run_round(
        prepared,
        search,
        cores=1,
        on_good_regions=chunks.append,
    )
    assert result.end_reason == END_EVERY_COMBINATION
    assert len(calls) == 24
    slow = [original(prepared, positions) for positions in calls]
    sharpes = [
        value for item in slow if (value := daily_sharpe(prepared, item)) is not None
    ]
    assert sharpes
    assert result.tests == len(calls)
    assert result.discarded_tests == sum(1 for item in slow if item.discarded)
    assert result.best_score == max(item.score for item in slow)
    assert result.sharpe_count == len(sharpes)
    assert result.regions_evaluated == sum(
        int(item.regions.computed.sum()) for item in slow if item.regions is not None
    )
    expected_mean = sum(sharpes) / len(sharpes)
    expected_variance = sum((value - expected_mean) ** 2 for value in sharpes) / len(
        sharpes
    )
    assert result.sharpe_mean == pytest.approx(expected_mean, rel=1e-12)
    assert result.sharpe_variance == pytest.approx(expected_variance, rel=1e-12)
    assert result.sharpe_best == max(sharpes)
    rows = []
    direct_tests = 0
    total_good = 0
    for positions, item in zip(calls, slow):
        row, good_count = good_from_result(positions, item, 1, 0.0001)
        if row is not None:
            direct_tests += 1
            rows.append(row)
        total_good += good_count
    assert rows
    combined = flatten_chunks(chunks)
    assert combined is not None
    assert result.tests_with_good_region == direct_tests
    assert result.good_region_count == total_good
    assert result.stored_region_count == combined.size
    assert np.array_equal(
        combined.genes, np.concatenate([row["genes"] for row in rows])
    )
    for name in (
        "start",
        "end",
        "close",
        "trades",
        "net",
        "drawdown",
        "fr",
        "weekday_trades",
        "weekday_net",
    ):
        assert np.array_equal(
            getattr(combined, name),
            np.concatenate([row[name] for row in rows]),
        ), name

    stopped_search = search_with(
        tmp_path,
        max_tests_per_round=5,
        max_tests_without_new=0,
        batch_size=8,
        good_region_min_trades=1,
        good_region_min_fr=0.0001,
    )
    prepared_stop = make_prepared()
    scheduled = []

    class Scheduler:
        def __init__(self):
            self.positions = list(
                product(
                    *(
                        range(len(gene.values))
                        for gene in prepared_stop.round_item.genes
                    )
                )
            )
            self.cursor = 0

        def ask(self):
            chunk = self.positions[
                self.cursor : self.cursor + int(stopped_search.batch_size)
            ]
            self.cursor += len(chunk)
            return np.asarray(
                [
                    [
                        (position + 0.5) / len(gene.values)
                        for position, gene in zip(item, prepared_stop.round_item.genes)
                    ]
                    for item in chunk
                ],
                dtype=np.float64,
            )

        def tell(self, objective, measures):
            scheduled.append(len(objective))

    class EmptyArchive:
        def __len__(self):
            return 0

    layout = CellLayout.for_round(
        prepared_stop.round_item,
        stopped_search,
        tuple(param.name for param in prepared_stop.strategy.params),
        main_parameters=(),
    )
    guided = SimpleNamespace(
        scheduler=Scheduler(),
        archive=EmptyArchive(),
        layout=layout,
    )
    monkeypatch.setattr(search_round, "build_guided", lambda *args, **kwargs: guided)
    monkeypatch.setattr(search_round, "evaluate_test", original)
    stopped_chunks = []
    stopped = search_round.run_round(
        prepared_stop,
        stopped_search,
        cores=4,
        on_good_regions=stopped_chunks.append,
    )
    prefix = [
        tuple(positions)
        for positions in list(
            product(
                *(range(len(gene.values)) for gene in prepared_stop.round_item.genes)
            )
        )[:5]
    ]
    prefix_rows = []
    prefix_good = 0
    for positions in prefix:
        item = original(prepared_stop, positions)
        row, good_count = good_from_result(positions, item, 1, 0.0001)
        if row is not None:
            prefix_rows.append(row)
        prefix_good += good_count
    stopped_chunk = flatten_chunks(stopped_chunks)
    assert prefix_rows
    assert stopped.end_reason == END_LIMIT
    assert stopped.tests == 5
    assert stopped.good_region_count == prefix_good
    assert stopped.stored_region_count == stopped_chunk.size
    assert stopped.tests_with_good_region == len(prefix_rows)
    assert scheduled == []
    assert stopped_chunk is not None
    assert np.array_equal(
        stopped_chunk.genes,
        np.concatenate([row["genes"] for row in prefix_rows]),
    )
    assert np.array_equal(
        stopped_chunk.fr, np.concatenate([row["fr"] for row in prefix_rows])
    )


SCRIPT = r"""
import json, hashlib, sys
from pathlib import Path
import numpy as np
from numba import njit

from strategy_lab.config.load import load_config
from strategy_lab.mining.evaluation.prepared import prepare_round
from strategy_lab.mining.planning.rounds import Gene, Round
from strategy_lab.mining.search.search_round import run_round
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from trading_core.candles.model import Candles
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy
from trading_core.instruments.model import Instrument

@njit(nogil=True)
def sig(open_, high, low, close, volume, tick, point, level):
    size = close.shape[0]
    long_ = np.zeros(size, dtype=np.bool_)
    short = np.zeros(size, dtype=np.bool_)
    for index in range(size):
        if close[index] == level:
            long_[index] = True
    return long_, short

strategy = Strategy(
    name="proc_probe", label="Proc probe",
    params=(ParamSpec(name="level", label="Level", kind="signal", type="int", min=0, max=None, default=100, step=1, step_mode="fixed"),),
    warmup=lambda values: 0, signal=sig,
)
instrument = Instrument(
    source_folder="PROBE", source_symbol="PROBE", price_scale=1, tick_size=1,
    point_value=1.0, currency="BRL", timezone="UTC", clock_offset_minutes=0,
    brokerage=0.0, fees=0.0, slippage_ticks=0, holdout_months=1,
)
rows = []
for offset in range(5):
    day = np.datetime64("2026-03-02", "D") + np.timedelta64(offset, "D")
    for minute in range(540, 611):
        close = 100 + ((minute - 540) % 7)
        open_ = 100 + ((minute - 541) % 7)
        rows.append((day, minute, open_, max(open_, close) + 1, min(open_, close) - 1, close))
stamps = np.array([day + np.timedelta64(minute, "m") for day, minute, *_ in rows], dtype="datetime64[us]")
matrix = np.array([row[2:] for row in rows], dtype=np.int64)
candles = Candles(ts=stamps, open=matrix[:, 0].copy(), high=matrix[:, 1].copy(), low=matrix[:, 2].copy(), close=matrix[:, 3].copy(), volume=np.ones(len(rows), dtype=np.int64))
genes = (
    Gene("level", (100, 102, 104)),
    Gene("stop", (10000, 20000)),
    Gene("target", (2.0, 3.0)),
    Gene("window_start", ("09:00", "09:30")),
)
round_item = Round(
    timeframe="M1", direction="long", stop_type="points",
    target_type="stop_multiple", exit_mode="no_signal_exit",
    key="M1:long:points:stop_multiple:no_signal_exit",
    genes=genes, combinations=3 * 2 * 2 * 2,
)
prepared = prepare_round(
    candles, strategy, round_item, instrument, weekdays=(1, 2, 3, 4, 5),
    last_entry_time=600, forced_close_time=600, time_step_minutes=30,
    min_weekdays=1, good_region_min_trades=1, signal_cache=SignalCache(0),
)
search = load_config(Path(sys.argv[1]), "search").model.model_copy(update={
    "max_tests_per_round": 10,
    "max_tests_without_new": 0,
    "batch_size": 8,
    "good_region_min_trades": 1,
    "good_region_min_fr": 0.0001,
})
chunks = []
result = run_round(prepared, search, cores=2, on_good_regions=chunks.append)
digest = hashlib.sha256()
for chunk in chunks:
    for name in ("genes", "start", "end", "close", "weekday_mask", "trades", "net", "drawdown", "fr", "weekday_trades", "weekday_net"):
        digest.update(np.ascontiguousarray(getattr(chunk, name)).tobytes())
payload = {
    "end_reason": result.end_reason,
    "tests": result.tests,
    "discarded_tests": result.discarded_tests,
    "best_score": result.best_score,
    "sharpe_count": result.sharpe_count,
    "sharpe_mean": result.sharpe_mean,
    "sharpe_variance": result.sharpe_variance,
    "sharpe_best": result.sharpe_best,
    "regions_evaluated": result.regions_evaluated,
    "tests_with_good_region": result.tests_with_good_region,
    "good_region_count": result.good_region_count,
    "stored_region_count": result.stored_region_count,
    "last_find_test": result.last_find_test,
    "find_count": result.find_count,
    "tests_without_new": result.tests_without_new,
    "occupied_cells": result.occupied_cells,
    "total_cells": result.total_cells,
    "batches": result.batches,
    "good_hash": digest.hexdigest(),
}
print(json.dumps(payload, sort_keys=True))
"""


def test_two_processes_give_same_round_result(tmp_path):
    script = tmp_path / "round_child.py"
    script.write_text(SCRIPT, encoding="utf-8")
    config_root = tmp_path / "config_root"
    shutil.copytree(
        project_root() / "configs" / "defaults",
        config_root / "configs" / "defaults",
    )
    outputs = []
    for seed in ("1", "987654"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        completed = subprocess.run(
            [sys.executable, str(script), str(config_root)],
            cwd=project_root(),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
            check=True,
        )
        outputs.append(json.loads(completed.stdout.strip().splitlines()[-1]))
    assert outputs[0] == outputs[1]
    assert outputs[0]["tests"] == 10
    assert outputs[0]["end_reason"] == END_LIMIT
