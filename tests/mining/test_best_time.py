from types import SimpleNamespace

import numpy as np

from strategy_lab.mining.regions.near_copies import build_lines
from strategy_lab.mining.search import round_regions, search_round
from strategy_lab.mining.search.round_result import END_EVERY_COMBINATION
from round_support import make_prepared, search_with


def make_regions(pair_end, pair_close, trades, fr, computed=None):
    trades = np.asarray(trades, dtype=np.int64)
    pair_count = len(pair_end)
    group_count = trades.shape[1]
    if computed is None:
        computed = np.ones((pair_count, group_count), dtype=np.bool_)
    else:
        computed = np.asarray(computed, dtype=np.bool_)
    return SimpleNamespace(
        pair_end=np.asarray(pair_end, dtype=np.int64),
        pair_close=np.asarray(pair_close, dtype=np.int64),
        trades=trades,
        net=np.zeros((pair_count, group_count), dtype=np.float64),
        drawdown=np.ones((pair_count, group_count), dtype=np.float64),
        fr=np.asarray(fr, dtype=np.float64),
        computed=computed,
        weekday_trades=np.zeros((pair_count, 5), dtype=np.int64),
        weekday_net=np.zeros((pair_count, 5), dtype=np.float64),
    )


def make_prepared_for(groups):
    grid = SimpleNamespace(group_masks=np.asarray(groups, dtype=np.int64))
    return SimpleNamespace(grids={540: grid})


def make_result(regions):
    return SimpleNamespace(
        discarded=False,
        score=1.0,
        regions=regions,
        trades=None,
        best=SimpleNamespace(start=540),
    )


def selected_rows(chunk):
    return sorted(
        zip(
            chunk.weekday_mask.tolist(),
            chunk.start.tolist(),
            chunk.end.tolist(),
            chunk.close.tolist(),
            chunk.trades.tolist(),
            chunk.fr.tolist(),
        )
    )


def test_selects_best_pair_in_each_weekday_group_and_counts_all_good_regions():
    regions = make_regions(
        [570, 600, 630],
        [600, 600, 600],
        trades=[[450, 430], [600, 500], [399, 450]],
        fr=[[5.0, 8.0], [7.0, 7.5], [9.0, 4.0]],
    )
    prepared = make_prepared_for([6, 22])
    result = make_result(regions)
    chunk = round_regions.good_chunk_for_test(prepared, (0, 0, 0, 0), result, 400, 2.0)
    assert chunk is not None
    assert round_regions.good_region_count_for_test(result, 400, 2.0) == 5
    assert selected_rows(chunk) == [
        (6, 540, 600, 600, 600, 7.0),
        (22, 540, 570, 600, 430, 8.0),
    ]
    batch = round_regions.tracker_batch_for_test(
        prepared, (0, 0, 0, 0), result, 400, 5.0, 4
    )
    assert batch.size == 2
    assert sorted(batch.fr.tolist()) == [7.0, 8.0]


def test_tie_breaks_by_more_trades_then_smaller_end_then_smaller_close():
    prepared = make_prepared_for([6])
    base = make_regions(
        [570, 570, 600],
        [630, 600, 600],
        trades=[[500], [500], [500]],
        fr=[[5.0], [5.0], [5.0]],
    )
    chunk = round_regions.good_chunk_for_test(
        prepared, (0,), make_result(base), 400, 2.0
    )
    assert selected_rows(chunk) == [(6, 540, 570, 600, 500, 5.0)]
    trades = make_regions(
        [570, 600], [600, 600], trades=[[400], [500]], fr=[[5.0], [5.0]]
    )
    chunk = round_regions.good_chunk_for_test(
        prepared, (0,), make_result(trades), 400, 2.0
    )
    assert selected_rows(chunk) == [(6, 540, 600, 600, 500, 5.0)]


def test_tie_breaks_by_smaller_end_before_smaller_close():
    prepared = make_prepared_for([6])
    regions = make_regions(
        [570, 600],
        [630, 600],
        trades=[[500], [500]],
        fr=[[5.0], [5.0]],
    )
    chunk = round_regions.good_chunk_for_test(
        prepared, (0,), make_result(regions), 400, 2.0
    )
    assert selected_rows(chunk) == [(6, 540, 570, 630, 500, 5.0)]


def test_tracker_batch_enforces_seed_min_fr():
    prepared = make_prepared_for([6, 22])
    regions = make_regions(
        [570],
        [600],
        trades=[[500, 500]],
        fr=[[4.0, 6.0]],
    )
    result = make_result(regions)
    chunk = round_regions.good_chunk_for_test(prepared, (0,), result, 400, 2.0)
    assert sorted(chunk.fr.tolist()) == [4.0, 6.0]
    batch = round_regions.tracker_batch_for_test(prepared, (0,), result, 400, 5.0, 1)
    assert batch.size == 1
    assert batch.fr.tolist() == [6.0]
    assert batch.weekday_mask.tolist() == [22]


def test_good_mask_ignores_computed_false_and_below_thresholds():
    prepared = make_prepared_for([6])
    regions = make_regions(
        [570, 600],
        [600, 600],
        trades=[[500], [500]],
        fr=[[9.0], [9.0]],
        computed=[[False], [True]],
    )
    result = make_result(regions)
    chunk = round_regions.good_chunk_for_test(prepared, (0,), result, 400, 2.0)
    assert selected_rows(chunk) == [(6, 540, 600, 600, 500, 9.0)]
    low = make_regions([570], [600], trades=[[399]], fr=[[9.0]])
    assert (
        round_regions.good_chunk_for_test(prepared, (0,), make_result(low), 400, 2.0)
        is None
    )
    assert round_regions.good_region_count_for_test(make_result(low), 400, 2.0) == 0
    low_fr = make_regions([570], [600], trades=[[500]], fr=[[1.9]])
    assert (
        round_regions.good_chunk_for_test(prepared, (0,), make_result(low_fr), 400, 2.0)
        is None
    )


def test_different_tests_do_not_compete_and_good_count_survives(tmp_path, monkeypatch):
    prepared = make_prepared()
    grid = prepared.grids[540]
    group_count = len(grid.group_masks)
    pair_count = grid.pair_end.size
    computed = np.zeros((pair_count, group_count), dtype=np.bool_)
    computed[:, :2] = True
    trades = np.full((pair_count, group_count), 500, dtype=np.int64)
    fr = np.full((pair_count, group_count), 5.0, dtype=np.float64)
    fr[1, :] = 6.0
    regions = make_regions(
        grid.pair_end,
        grid.pair_close,
        trades=trades,
        fr=fr,
        computed=computed,
    )

    def fake(prepared_arg, positions):
        return make_result(regions)

    monkeypatch.setattr(search_round, "evaluate_test", fake)
    search = search_with(
        tmp_path,
        max_tests_per_round=24,
        max_tests_without_new=0,
        batch_size=7,
        good_region_min_fr=2.0,
    )
    chunks = []
    result = search_round.run_round(
        prepared, search, cores=1, on_good_regions=chunks.append
    )
    assert result.end_reason == END_EVERY_COMBINATION
    assert result.tests == 24
    assert len(chunks) == 4
    assert sum(chunk.size for chunk in chunks) == 24 * 2
    assert result.good_region_count == 24 * 2 * pair_count
    assert result.stored_region_count == 24 * 2
    assert result.tests_with_good_region == 24
    masks = np.concatenate([chunk.weekday_mask for chunk in chunks])
    assert set(masks.tolist()) == {1, 2}


def test_repeated_times_in_one_group_become_one_member_without_marker():
    regions = make_regions(
        [570, 600, 630],
        [600, 600, 630],
        trades=[[500], [500], [500]],
        fr=[[6.0], [7.0], [8.0]],
    )
    prepared = make_prepared_for([6])
    chunk = round_regions.good_chunk_for_test(
        prepared, (0,), make_result(regions), 400, 2.0
    )
    assert chunk.size == 1
    lines = build_lines(
        chunk.as_batch(),
        near_copy_max_steps=2,
        good_region_min_trades=400,
        good_region_min_fr=2.0,
        good_marker_min_members=2,
        seed_min_fr=5.0,
    )
    assert len(lines) == 1
    assert lines[0].member_count == 1
    assert lines[0].good_marker is False
