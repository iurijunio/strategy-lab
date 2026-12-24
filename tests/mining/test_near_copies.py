import numpy as np
import pytest

from strategy_lab.mining.regions.near_copies import (
    REASON_BEST_FR_BELOW_SEED_MIN,
    build_lines,
)
from strategy_lab.mining.regions.region_batch import RegionBatch


def make_batch(rows, gene_count=None):
    if not rows:
        count = 0 if gene_count is None else gene_count
        return RegionBatch(
            genes=np.empty((0, count), dtype=np.int64),
            start=np.empty(0, dtype=np.int64),
            end=np.empty(0, dtype=np.int64),
            close=np.empty(0, dtype=np.int64),
            weekday_mask=np.empty(0, dtype=np.int64),
            trades=np.empty(0, dtype=np.int64),
            fr=np.empty(0, dtype=np.float64),
        )
    genes = np.asarray([row[0] for row in rows], dtype=np.int64)
    if genes.ndim == 1:
        genes = genes.reshape(len(rows), 1)
    return RegionBatch(
        genes=genes,
        start=np.asarray([row[1] for row in rows], dtype=np.int64),
        end=np.asarray([row[2] for row in rows], dtype=np.int64),
        close=np.asarray([row[3] for row in rows], dtype=np.int64),
        weekday_mask=np.asarray([row[4] for row in rows], dtype=np.int64),
        trades=np.asarray([row[5] for row in rows], dtype=np.int64),
        fr=np.asarray([row[6] for row in rows], dtype=np.float64),
    )


def region(
    fr,
    genes=(0,),
    *,
    start=540,
    end=570,
    close=600,
    mask=6,
    trades=400,
):
    return (genes, start, end, close, mask, trades, fr)


def batch_of(*rows):
    return make_batch(rows)


def build(
    batch,
    *,
    max_steps=2,
    marker=3,
    seed=5.0,
    min_trades=400,
    min_fr=2.0,
):
    return build_lines(
        batch,
        near_copy_max_steps=max_steps,
        good_region_min_trades=min_trades,
        good_region_min_fr=min_fr,
        good_marker_min_members=marker,
        seed_min_fr=seed,
    )


def row_content(batch, index):
    return (
        tuple(int(value) for value in batch.genes[index]),
        int(batch.start[index]),
        int(batch.end[index]),
        int(batch.close[index]),
        int(batch.weekday_mask[index]),
        int(batch.trades[index]),
        float(batch.fr[index]),
    )


def line_signature(batch, line):
    return (
        row_content(batch, line.leader),
        tuple(row_content(batch, index) for index in line.members),
        line.median_fr,
        line.best_fr,
        line.member_count,
        line.good_marker,
        line.to_scan,
        line.reason,
    )


def shuffle_batch(batch, order):
    return RegionBatch(
        genes=batch.genes[order],
        start=batch.start[order],
        end=batch.end[order],
        close=batch.close[order],
        weekday_mask=batch.weekday_mask[order],
        trades=batch.trades[order],
        fr=batch.fr[order],
    )


def test_isolated_region_is_a_line_of_one():
    result = build(batch_of(region(3.0)))
    assert len(result) == 1
    line = result[0]
    assert line.leader == 0
    assert line.members == (0,)
    assert line.member_count == 1
    assert line.median_fr == 3.0
    assert line.best_fr == 3.0
    assert line.good_marker is False
    assert line.to_scan is False
    assert line.reason == REASON_BEST_FR_BELOW_SEED_MIN


def test_chain_does_not_join_distant_configurations():
    batch = batch_of(
        region(8.0, (0,)),
        region(7.0, (2,)),
        region(6.0, (4,)),
    )
    result = build(batch, marker=2)
    assert len(result) == 2
    first, second = result
    assert set(first.members) == {0, 1}
    assert first.leader == 0
    assert set(second.members) == {2}
    assert second.leader == 2


@pytest.mark.parametrize(
    "left_mask,right_mask,near",
    [
        (6, 22, True),
        (22, 6, True),
        (6, 6, True),
        (18, 22, True),
        (6, 18, False),
        (6, 5, False),
        (6, 7, True),
        (6, 10, False),
        (6, 62, False),
    ],
)
def test_weekday_mask_difference(left_mask, right_mask, near):
    batch = batch_of(
        region(8.0, (0,), mask=left_mask),
        region(7.0, (0,), mask=right_mask),
    )
    result = build(batch)
    assert len(result) == (1 if near else 2)


@pytest.mark.parametrize(
    "field,value,line_count",
    [
        ("start", 570, 2),
        ("end", 600, 1),
        ("close", 630, 1),
    ],
)
def test_start_is_the_only_separating_window_field(field, value, line_count):
    options = {"start": 540, "end": 570, "close": 600}
    options[field] = value
    batch = batch_of(
        region(8.0, (0,)),
        region(7.0, (0,), **options),
    )
    result = build(batch)
    assert len(result) == line_count
    if line_count == 1:
        assert result[0].member_count == 2
    else:
        assert all(line.member_count == 1 for line in result)


def test_distance_two_is_near_and_three_is_not():
    near_batch = batch_of(region(8.0, (0,)), region(7.0, (2,)))
    assert len(build(near_batch, max_steps=2)) == 1
    far_batch = batch_of(region(8.0, (0,)), region(7.0, (3,)))
    assert len(build(far_batch, max_steps=2)) == 2


def test_distance_limit_applies_to_each_gene_separately():
    near_batch = batch_of(region(8.0, (0, 0)), region(7.0, (2, 2)))
    assert len(build(near_batch, max_steps=2)) == 1
    far_batch = batch_of(region(8.0, (0, 0)), region(7.0, (2, 3)))
    assert len(build(far_batch, max_steps=2)) == 2


def test_zero_steps_requires_identical_gene_positions():
    batch = batch_of(region(8.0, (0,)), region(7.0, (1,)))
    assert len(build(batch, max_steps=0)) == 2
    same = batch_of(region(8.0, (0,)), region(7.0, (0,)))
    assert len(build(same, max_steps=0)) == 1


def test_marker_with_two_and_three_members():
    two = batch_of(region(8.0, (0,)), region(7.0, (1,)))
    result_two = build(two, marker=3)
    assert len(result_two) == 1
    assert result_two[0].member_count == 2
    assert result_two[0].good_marker is False
    three = batch_of(
        region(8.0, (0,)),
        region(7.0, (1,)),
        region(6.0, (2,)),
    )
    result_three = build(three, marker=3)
    assert len(result_three) == 1
    assert result_three[0].member_count == 3
    assert result_three[0].good_marker is True


def test_marker_never_removes_lines():
    result = build(batch_of(region(3.0)), marker=10)
    assert len(result) == 1
    assert result[0].good_marker is False


def test_seed_cutoff_uses_best_member_of_line():
    passing = build(batch_of(region(5.0, (0,)), region(2.0, (1,))))
    assert passing[0].best_fr == 5.0
    assert passing[0].to_scan is True
    assert passing[0].reason is None
    below = build(batch_of(region(4.999, (0,)), region(2.0, (1,))))
    assert below[0].to_scan is False
    assert below[0].reason == REASON_BEST_FR_BELOW_SEED_MIN
    assert REASON_BEST_FR_BELOW_SEED_MIN == "best_fr_below_seed_min"


def test_leader_with_fr_five_and_low_members_sends_whole_line():
    batch = batch_of(
        region(8.1, (0,)),
        region(4.2, (1,)),
        region(3.9, (2,)),
        region(3.5, (1,)),
        region(2.0, (2,)),
    )
    result = build(batch)
    assert len(result) == 1
    line = result[0]
    assert line.member_count == 5
    assert line.best_fr == 8.1
    assert line.to_scan is True
    assert line.reason is None
    assert line.median_fr == pytest.approx(3.9)


def test_median_with_odd_and_even_member_counts():
    odd = batch_of(
        region(8.0, (0,)),
        region(4.0, (1,)),
        region(2.0, (2,)),
    )
    assert build(odd)[0].median_fr == pytest.approx(4.0)
    even = batch_of(
        region(10.0, (2,)),
        region(8.0, (1,)),
        region(4.0, (0,)),
        region(2.0, (3,)),
    )
    assert build(even)[0].median_fr == pytest.approx(6.0)


def test_best_order_breaks_fr_tie_by_more_trades():
    batch = batch_of(
        region(5.0, (0,), trades=400),
        region(5.0, (1,), trades=500),
    )
    result = build(batch)
    assert len(result) == 1
    assert result[0].leader == 1
    assert result[0].members[0] == 1


def test_best_order_tie_uses_positions_window_and_mask():
    batch = batch_of(
        region(5.0, (2, 1)),
        region(5.0, (1, 2)),
    )
    result = build(batch)
    assert result[0].leader == 1
    batch_window = batch_of(
        region(5.0, (0,), start=540),
        region(5.0, (0,), start=570),
    )
    result_window = build(batch_window)
    assert [line.leader for line in result_window] == [0, 1]
    batch_mask = batch_of(
        region(5.0, (0,), mask=12),
        region(5.0, (0,), mask=3),
    )
    result_mask = build(batch_mask)
    assert [line.leader for line in result_mask] == [1, 0]
    assert all(len(line.members) == 1 for line in result_mask)


def test_lines_sorted_by_median_fr_with_deterministic_tie():
    batch = batch_of(
        region(3.0, (0,), start=600),
        region(8.0, (10,), start=540),
        region(4.0, (20,), start=540),
        region(4.0, (30,), start=540),
    )
    result = build(batch)
    assert [line.median_fr for line in result] == [8.0, 4.0, 4.0, 3.0]
    assert result[1].leader < result[2].leader
    assert (
        row_content(batch, result[1].leader)[0]
        < row_content(batch, result[2].leader)[0]
    )


def test_leader_is_always_first_member():
    batches = [
        batch_of(region(8.0, (0,)), region(7.0, (1,)), region(6.0, (2,))),
        batch_of(
            region(8.0, (0,), mask=6),
            region(7.0, (2,), mask=22),
            region(6.0, (4,), mask=6),
            region(5.0, (10,), mask=18, end=600),
        ),
    ]
    for batch in batches:
        for line in build(batch):
            assert line.leader == line.members[0]


def test_shuffled_rows_give_same_lines():
    batch = batch_of(
        region(8.0, (0,), mask=6),
        region(7.0, (2,), mask=22),
        region(6.0, (4,), mask=6),
        region(5.0, (10,), mask=18, end=600),
        region(4.5, (10,), mask=6, end=600),
        region(4.0, (0,), start=570),
        region(3.0, (10,), mask=6),
    )
    expected = [line_signature(batch, line) for line in build(batch)]
    rng = np.random.default_rng(7)
    for _ in range(5):
        order = rng.permutation(len(batch.fr))
        shuffled = shuffle_batch(batch, order)
        got = [line_signature(shuffled, line) for line in build(shuffled)]
        assert got == expected


def test_empty_input_gives_no_lines():
    batch = make_batch((), gene_count=3)
    assert build(batch) == ()


def test_refuses_regions_below_good_thresholds():
    low_trades = batch_of(region(6.0, trades=399))
    with pytest.raises(ValueError):
        build(low_trades)
    low_fr = batch_of(region(1.99))
    with pytest.raises(ValueError):
        build(low_fr)
    missing = batch_of(region(float("nan")))
    with pytest.raises(ValueError):
        build(missing)


def slow_reference(
    batch,
    *,
    near_copy_max_steps,
    good_region_min_trades,
    good_region_min_fr,
    good_marker_min_members,
    seed_min_fr,
):
    n = len(batch.fr)
    genes = batch.genes
    gene_count = genes.shape[1] if n else 0

    def key(index):
        values = tuple(int(value) for value in genes[index][:gene_count])
        return (
            -float(batch.fr[index]),
            -int(batch.trades[index]),
            int(batch.start[index]),
            int(batch.end[index]),
            int(batch.close[index]),
            int(batch.weekday_mask[index]),
            values,
        )

    def near(left, right):
        if int(batch.start[left]) != int(batch.start[right]):
            return False
        if int(batch.weekday_mask[left] ^ batch.weekday_mask[right]).bit_count() > 1:
            return False
        for column in range(gene_count):
            if abs(int(genes[left, column]) - int(genes[right, column])) > (
                near_copy_max_steps
            ):
                return False
        return True

    remaining = set(range(n))
    lines = []
    while remaining:
        leader = min(remaining, key=key)
        members = [index for index in remaining if near(leader, index)]
        members.sort(key=key)
        for index in members:
            remaining.remove(index)
        values = [float(batch.fr[index]) for index in members]
        best = max(values)
        median = float(np.median(np.asarray(values, dtype=np.float64)))
        lines.append(
            (
                leader,
                tuple(members),
                median,
                best,
                len(members),
                len(members) >= good_marker_min_members,
                best >= seed_min_fr,
                None if best >= seed_min_fr else "best_fr_below_seed_min",
            )
        )
    lines.sort(key=lambda line: (-line[2], -line[3], key(line[0])))
    return lines


def test_random_batches_match_slow_reference_and_cover_every_region():
    rng = np.random.default_rng(1234)
    for trial in range(80):
        n = int(rng.integers(1, 13))
        gene_count = int(rng.integers(1, 4))
        rows = []
        for _ in range(n):
            genes = tuple(int(value) for value in rng.integers(0, 7, gene_count))
            fr = float(rng.choice([2.0, 2.5, 4.0, 5.0, 6.0, 8.0, 9.0]))
            trades = int(rng.choice([400, 450, 500]))
            rows.append(
                region(
                    fr,
                    genes,
                    start=int(rng.choice([540, 570])),
                    end=int(rng.choice([570, 600])),
                    close=int(rng.choice([600, 630])),
                    mask=int(rng.choice([6, 10, 18, 22, 7])),
                    trades=trades,
                )
            )
        batch = make_batch(rows)
        params = {
            "near_copy_max_steps": int(rng.integers(0, 4)),
            "good_region_min_trades": 400,
            "good_region_min_fr": 2.0,
            "good_marker_min_members": int(rng.integers(1, 5)),
            "seed_min_fr": float(rng.choice([4.0, 5.0, 6.0])),
        }
        expected = slow_reference(batch, **params)
        got = build_lines(batch, **params)
        assert [
            (
                row_content(batch, line[0]),
                tuple(row_content(batch, index) for index in line[1]),
                line[2],
                line[3],
                line[4],
                line[5],
                line[6],
                line[7],
            )
            for line in expected
        ] == [line_signature(batch, line) for line in got]
        seen = []
        for line in got:
            seen.extend(line.members)
        assert sorted(seen) == list(range(n))
        assert len(seen) == len(set(seen))
