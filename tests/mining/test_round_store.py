import json
import subprocess
import sys
import textwrap

import numpy as np
import pytest

from round_support import make_prepared, probe_round, search_with

from strategy_lab.config.paths import project_root
from strategy_lab.mining.search import search_round
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from strategy_lab.mining.regions.near_copies import build_lines
from strategy_lab.mining.files.round_files import TEMP_PREFIX, remove_round_leftovers
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.mining.search import round_state
from strategy_lab.mining.search.round_regions import combine_chunks
from strategy_lab.mining.search.round_result import (
    END_STOPPED_BY_CALLER,
    GoodRegionChunk,
)
from strategy_lab.mining.files.round_store import run_and_store_round
from strategy_lab.mining.files.round_summary import RoundSummary


def summary_search(tmp_path, **changes):
    defaults = {
        "max_tests_per_round": 100,
        "max_tests_without_new": 0,
        "batch_size": 7,
        "good_region_min_fr": 0.0001,
    }
    defaults.update(changes)
    return search_with(tmp_path, **defaults)


def lines_for(search, chunks):
    batch = combine_chunks(chunks).as_batch()
    return build_lines(
        batch,
        near_copy_max_steps=int(search.near_copy_max_steps),
        good_region_min_trades=int(search.good_region_min_trades),
        good_region_min_fr=float(search.good_region_min_fr),
        good_marker_min_members=int(search.good_marker_min_members),
        seed_min_fr=float(search.seed_min_fr),
    )


def test_run_and_store_matches_chunks_lines_and_summary(tmp_path):
    search = summary_search(tmp_path)
    prepared = make_prepared()
    direct_chunks = []
    direct = search_round.run_round(
        prepared,
        search,
        cores=1,
        on_good_regions=direct_chunks.append,
    )
    assert direct_chunks
    folder = tmp_path / "saida com espaço ç"
    summary = run_and_store_round(folder, make_prepared(), search, cores=1)
    assert isinstance(summary, RoundSummary)
    stored = read_round(folder, prepared.round_item.key)
    flat = combine_chunks(direct_chunks)
    assert np.array_equal(stored.regions["start"], flat.start)
    assert np.array_equal(stored.regions["end"], flat.end)
    assert np.array_equal(stored.regions["close"], flat.close)
    assert np.array_equal(stored.regions["weekday_mask"], flat.weekday_mask)
    assert np.array_equal(stored.regions["trades"], flat.trades)
    assert np.array_equal(stored.regions["net"], flat.net)
    assert np.array_equal(stored.regions["drawdown"], flat.drawdown)
    assert np.array_equal(stored.regions["fr"], flat.fr)
    for column, gene in enumerate(prepared.round_item.genes):
        assert np.array_equal(
            stored.regions[f"position_{gene.name}"], flat.genes[:, column]
        )
    expected_lines = lines_for(search, direct_chunks)
    assert stored.lines == expected_lines
    assert summary.round_key == direct.round_key
    assert summary.end_reason == direct.end_reason
    assert summary.tests == direct.tests
    assert summary.discarded_tests == direct.discarded_tests
    assert summary.tests_with_good_region == direct.tests_with_good_region
    assert summary.good_region_count == direct.good_region_count
    assert summary.stored_region_count == direct.stored_region_count
    assert summary.stored_region_count == flat.size
    assert summary.lines == len(expected_lines)
    assert summary.lines_to_scan == sum(line.to_scan for line in expected_lines)
    assert summary.last_find_test == direct.last_find_test
    assert summary.find_count == direct.find_count
    assert summary.regions_evaluated == direct.regions_evaluated
    assert summary.tests_without_acceptable_region == (
        direct.tests - direct.sharpe_count
    )
    assert summary.sharpe_count == direct.sharpe_count
    assert summary.sharpe_mean == direct.sharpe_mean
    assert summary.sharpe_variance == direct.sharpe_variance
    assert summary.sharpe_best == direct.sharpe_best
    assert isinstance(summary.elapsed_seconds, float)
    payload = summary.to_dict()
    assert set(payload) == {
        "round_key",
        "end_reason",
        "tests",
        "discarded_tests",
        "tests_with_good_region",
        "good_region_count",
        "stored_region_count",
        "lines",
        "lines_to_scan",
        "elapsed_seconds",
        "last_find_test",
        "find_count",
        "regions_evaluated",
        "tests_without_acceptable_region",
        "sharpe_count",
        "sharpe_mean",
        "sharpe_variance",
        "sharpe_best",
    }
    assert json.loads(json.dumps(payload)) == payload


def test_run_and_store_clears_signal_cache(tmp_path):
    search = summary_search(tmp_path, max_tests_per_round=10, batch_size=8)
    cache = SignalCache.from_megabytes(1)
    prepared = make_prepared(cache=cache)
    run_and_store_round(tmp_path / "cache round", prepared, search, cores=1)
    assert len(cache) == 0
    assert cache.size_bytes == 0


def test_one_and_sixteen_threads_store_identical_content(tmp_path):
    search = summary_search(
        tmp_path,
        max_tests_per_round=10,
        max_tests_without_new=0,
        batch_size=8,
        good_region_min_fr=0.0001,
    )
    first_folder = tmp_path / "one"
    second_folder = tmp_path / "sixteen"
    first_summary = run_and_store_round(first_folder, make_prepared(), search, cores=1)
    second_summary = run_and_store_round(
        second_folder, make_prepared(), search, cores=16
    )
    first = read_round(first_folder, probe_round().key)
    second = read_round(second_folder, probe_round().key)
    assert first.columns == second.columns
    assert first.lines == second.lines
    assert np.array_equal(first.line_of_region, second.line_of_region)
    for name in first.columns:
        assert np.array_equal(first.regions[name], second.regions[name]), name
    left = first_summary.to_dict()
    right = second_summary.to_dict()
    left.pop("elapsed_seconds")
    right.pop("elapsed_seconds")
    assert left == right
    assert first_summary.tests == 10
    assert first_summary.good_region_count > 0


def test_caller_stop_and_error_mid_round_leave_no_files(tmp_path):
    search = summary_search(tmp_path, batch_size=8, max_tests_per_round=100)
    stopped = run_and_store_round(
        tmp_path / "stopped",
        make_prepared(),
        search,
        cores=1,
        on_batch=lambda progress: True,
    )
    assert stopped.end_reason == END_STOPPED_BY_CALLER
    stopped_folder = tmp_path / "stopped"
    assert not list(stopped_folder.rglob("*.parquet"))
    assert not [path for path in stopped_folder.iterdir() if path.is_file()]

    def fail(progress):
        raise RuntimeError("cancelled by error")

    failed_folder = tmp_path / "failed"
    with pytest.raises(RuntimeError, match="cancelled by error"):
        run_and_store_round(
            failed_folder,
            make_prepared(),
            search,
            cores=1,
            on_batch=fail,
        )
    assert not list(failed_folder.rglob("*.parquet"))
    assert not [path for path in failed_folder.iterdir() if path.is_file()]


def test_writer_refusal_stops_round_without_partial_files(tmp_path, monkeypatch):
    prepared = make_prepared()
    search = summary_search(tmp_path, batch_size=6, max_tests_per_round=100)

    def bad_chunk(prepared_arg, positions, result, min_trades, min_fr):
        start = prepared_arg.window_starts[0]
        grid = prepared_arg.grids[start]
        return GoodRegionChunk(
            genes=np.asarray([positions], dtype=np.int64),
            start=np.asarray([start], dtype=np.int64),
            end=np.asarray([grid.pair_end[0]], dtype=np.int64),
            close=np.asarray([grid.pair_close[0]], dtype=np.int64),
            weekday_mask=np.asarray([grid.group_masks[0]], dtype=np.int64),
            trades=np.asarray([1], dtype=np.int64),
            net=np.asarray([np.nan], dtype=np.float64),
            drawdown=np.asarray([1.0], dtype=np.float64),
            fr=np.asarray([np.nan], dtype=np.float64),
            weekday_trades=np.asarray([[1, 0, 0, 0, 0]], dtype=np.int64),
            weekday_net=np.asarray([[np.nan, 0.0, 0.0, 0.0, 0.0]], dtype=np.float64),
        )

    monkeypatch.setattr(round_state, "good_chunk_for_test", bad_chunk)
    folder = tmp_path / "refused"
    with pytest.raises(ValueError, match="non-finite values in 'net'"):
        run_and_store_round(folder, prepared, search, cores=1)
    assert not list(folder.rglob("*.parquet"))
    assert not [path for path in folder.iterdir() if path.is_file()]


CHILD = r"""
import sys
import time
from pathlib import Path

import numpy as np

from strategy_lab.mining.search.round_result import GoodRegionChunk
from strategy_lab.mining.files.round_writer import RoundWriter
from strategy_lab.mining.planning.rounds import Gene, Round

folder = Path(sys.argv[1])
genes = (
    Gene("level", (100, 102)),
    Gene("stop", (100, 200)),
    Gene("target", (2.0, 3.0)),
    Gene("window_start", ("09:00", "09:30")),
)
round_item = Round(
    timeframe="M1",
    direction="long",
    stop_type="points",
    target_type="stop_multiple",
    exit_mode="no_signal_exit",
    key="M1:long:points:stop_multiple:no_signal_exit",
    genes=genes,
    combinations=16,
)
writer = RoundWriter(folder, round_item, (1, 2, 3, 4, 5))
chunk = GoodRegionChunk(
    genes=np.array([[0, 0, 0, 0]], dtype=np.int64),
    start=np.array([540], dtype=np.int64),
    end=np.array([600], dtype=np.int64),
    close=np.array([600], dtype=np.int64),
    weekday_mask=np.array([6], dtype=np.int64),
    trades=np.array([450], dtype=np.int64),
    net=np.array([100.0], dtype=np.float64),
    drawdown=np.array([50.0], dtype=np.float64),
    fr=np.array([2.0], dtype=np.float64),
    weekday_trades=np.array([[90, 225, 225, 90, 90]], dtype=np.int64),
    weekday_net=np.array([[20.0, 20.0, 20.0, 20.0, 20.0]], dtype=np.float64),
)
for _ in range(3):
    writer.on_good_regions(chunk)
print("ready", flush=True)
time.sleep(120)
"""


def test_killed_child_leaves_no_complete_round_and_new_run_works(tmp_path):
    folder = tmp_path / "child round"
    script = tmp_path / "child.py"
    script.write_text(textwrap.dedent(CHILD), encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, str(script), str(folder)],
        cwd=project_root(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        line = process.stdout.readline().strip()
        if line != "ready":
            error = process.stderr.read()
            raise AssertionError(f"child did not start: {line!r} {error}")
    finally:
        process.kill()
        process.wait(timeout=30)
    round_dir = folder / "M1"
    assert not list(round_dir.glob("*.regions.parquet"))
    assert not list(round_dir.glob("*.lines.parquet"))
    leftovers = [
        path for path in round_dir.iterdir() if path.name.startswith(TEMP_PREFIX)
    ]
    assert leftovers
    removed = remove_round_leftovers(folder)
    assert set(removed) == set(leftovers)
    assert not leftovers[0].exists()
    search = summary_search(tmp_path, max_tests_per_round=6, batch_size=3)
    summary = run_and_store_round(folder, make_prepared(), search, cores=1)
    stored = read_round(folder, probe_round().key)
    assert summary.tests == 6
    assert stored.round_key == probe_round().key
    assert not [
        path for path in round_dir.iterdir() if path.name.startswith(TEMP_PREFIX)
    ]
