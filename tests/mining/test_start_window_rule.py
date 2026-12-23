import numpy as np
import pytest

from strategy_lab.mining.regions.new_finds import NewFindTracker
from strategy_lab.mining.regions.near_copies import build_lines
from strategy_lab.mining.regions.region_batch import RegionBatch


def region(fr, genes=(0,), *, start=540, end=570, close=600, mask=6, trades=400):
    return (genes, start, end, close, mask, trades, fr)


def make_batch(*rows):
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


def build(batch, *, max_steps=2):
    return build_lines(
        batch,
        near_copy_max_steps=max_steps,
        good_region_min_trades=400,
        good_region_min_fr=2.0,
        good_marker_min_members=3,
        seed_min_fr=5.0,
    )


def tracker(*, max_steps=2):
    return NewFindTracker(
        near_copy_max_steps=max_steps,
        good_region_min_trades=400,
        seed_min_fr=5.0,
    )


@pytest.mark.parametrize(
    "right",
    [
        {"end": 600},
        {"close": 630},
        {"end": 600, "close": 630},
    ],
)
def test_end_or_close_change_keeps_one_line_with_member_values(right):
    left = region(8.0, (0,), end=570, close=600)
    other = region(7.0, (1,), **right)
    batch = make_batch(left, other)
    result = build(batch)
    assert len(result) == 1
    line = result[0]
    assert set(line.members) == {0, 1}
    assert line.member_count == 2
    assert {
        (int(batch.end[index]), int(batch.close[index])) for index in line.members
    } == {
        (570, 600),
        (other[2], other[3]),
    }


def test_different_start_makes_separate_lines_and_finds():
    batch = make_batch(
        region(8.0, (0,), start=540),
        region(7.0, (1,), start=570),
    )
    result = build(batch)
    assert len(result) == 2
    assert all(line.member_count == 1 for line in result)
    find = tracker()
    assert find.add_test(1, make_batch(region(6.0, (0,), start=540))) == 1
    assert find.add_test(2, make_batch(region(6.0, (1,), start=570))) == 1
    assert find.find_count == 2


@pytest.mark.parametrize(
    "options",
    [
        {"end": 600},
        {"close": 630},
        {"end": 600, "close": 630},
    ],
)
def test_end_or_close_change_is_not_a_new_find(options):
    find = tracker()
    assert find.add_test(1, make_batch(region(6.0, (0,), end=570, close=600))) == 1
    assert find.add_test(2, make_batch(region(6.0, (1,), **options))) == 0
    assert find.find_count == 1
    assert find.last_find_test == 1
    assert find.tests_without_new == 1


def test_rebuilt_tracker_ignores_end_and_close_changes():
    find = tracker()
    assert find.add_test(1, make_batch(region(6.0, (0,), end=570, close=600))) == 1
    state = find.snapshot()
    rebuilt = NewFindTracker.from_state(
        state,
        near_copy_max_steps=2,
        good_region_min_trades=400,
        seed_min_fr=5.0,
    )
    assert rebuilt.add_test(2, make_batch(region(6.0, (1,), end=600, close=630))) == 0
    assert rebuilt.add_test(3, make_batch(region(6.0, (1,), start=570))) == 1
    assert rebuilt.find_count == 2


def test_different_end_with_gene_steps_and_weekday_tolerance():
    near = make_batch(
        region(8.0, (0,), end=570),
        region(7.0, (2,), end=600),
    )
    assert len(build(near, max_steps=2)) == 1
    far = make_batch(
        region(8.0, (0,), end=570),
        region(7.0, (3,), end=600),
    )
    assert len(build(far, max_steps=2)) == 2
    one_day = make_batch(
        region(8.0, (0,), end=570, mask=6),
        region(7.0, (1,), end=600, mask=22),
    )
    assert len(build(one_day, max_steps=2)) == 1
    two_days = make_batch(
        region(8.0, (0,), end=570, mask=6),
        region(7.0, (1,), end=600, mask=18),
    )
    assert len(build(two_days, max_steps=2)) == 2


def test_tracker_uses_start_with_gene_steps_and_weekday_tolerance():
    find = tracker(max_steps=2)
    assert find.add_test(1, make_batch(region(6.0, (0,), end=570, mask=6))) == 1
    assert find.add_test(2, make_batch(region(6.0, (2,), end=600, mask=6))) == 0
    assert find.add_test(3, make_batch(region(6.0, (3,), end=600, mask=6))) == 1
    assert find.add_test(4, make_batch(region(6.0, (3,), end=600, mask=22))) == 0
    assert find.add_test(5, make_batch(region(6.0, (3,), end=600, mask=18))) == 1
    assert find.find_count == 3
