import numpy as np
import pytest

from strategy_lab.mining.regions.new_finds import NewFindState, NewFindTracker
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


def tracker(**overrides):
    options = {
        "near_copy_max_steps": 2,
        "good_region_min_trades": 400,
        "seed_min_fr": 5.0,
    }
    options.update(overrides)
    return NewFindTracker(**options)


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


def test_first_find_is_registered():
    find = tracker()
    assert find.add_test(1, batch_of(region(6.0, (0,)))) == 1
    assert find.find_count == 1
    assert find.last_find_test == 1
    assert find.tests_without_new == 0
    assert find.last_test_number == 1


def test_near_copy_of_registered_find_is_not_counted():
    find = tracker()
    assert find.add_test(1, batch_of(region(6.0, (0,)))) == 1
    assert find.add_test(2, batch_of(region(7.0, (2,)))) == 0
    assert find.find_count == 1
    assert find.last_find_test == 1
    assert find.tests_without_new == 1
    assert find.last_test_number == 2


def test_chain_compares_only_with_registered_finds():
    find = tracker()
    assert find.add_test(1, batch_of(region(6.0, (0,)))) == 1
    assert find.add_test(2, batch_of(region(6.0, (2,)))) == 0
    assert find.add_test(3, batch_of(region(6.0, (4,)))) == 1
    assert find.add_test(4, batch_of(region(6.0, (6,)))) == 0
    assert find.find_count == 2
    assert find.last_find_test == 3
    assert find.tests_without_new == 1


def test_several_regions_in_one_test_are_filtered_best_first():
    find = tracker()
    batch = batch_of(
        region(9.0, (0,)),
        region(8.0, (1,)),
        region(6.0, (10,)),
        region(5.5, (11,)),
    )
    assert find.add_test(1, batch) == 2
    assert find.find_count == 2
    assert find.last_find_test == 1
    frs = sorted(float(value) for value in find.finds.fr)
    assert frs == [6.0, 9.0]


def test_best_region_represents_test_regardless_of_row_order():
    rows = [region(6.0, (0,)), region(8.0, (1,))]
    first = tracker()
    assert first.add_test(1, batch_of(*rows)) == 1
    assert float(first.finds.fr[0]) == 8.0
    order = np.random.default_rng(3).permutation(2)
    second = tracker()
    assert second.add_test(1, shuffle_batch(batch_of(*rows), order)) == 1
    assert float(second.finds.fr[0]) == 8.0
    assert second.find_count == first.find_count


def test_same_window_and_mask_tolerance_apply_to_new_finds():
    find = tracker()
    assert find.add_test(1, batch_of(region(6.0, (0,), mask=6))) == 1
    assert find.add_test(2, batch_of(region(6.0, (0,), mask=22))) == 0
    assert find.add_test(3, batch_of(region(6.0, (0,), mask=18))) == 1
    assert find.add_test(4, batch_of(region(6.0, (0,), close=630))) == 1
    assert find.find_count == 3


def test_thresholds_ignore_low_trades_and_low_fr():
    find = tracker()
    assert (
        find.add_test(
            1,
            batch_of(
                region(6.0, (0,), trades=399),
                region(4.99, (10,)),
                region(5.0, (20,), trades=400),
            ),
        )
        == 1
    )
    assert find.find_count == 1
    assert find.tests_without_new == 0
    assert find.add_test(2, batch_of(region(4.99, (30,)))) == 0
    assert find.tests_without_new == 1


def test_empty_test_counts_as_without_new():
    find = tracker()
    assert find.add_test(1, batch_of(region(6.0, (0,)))) == 1
    assert find.add_test(2, make_batch((), gene_count=1)) == 0
    assert find.tests_without_new == 1
    assert find.last_find_test == 1


def test_exact_stop_position_after_limit():
    find = tracker()
    assert find.add_test(1, batch_of(region(6.0, (0,)))) == 1
    assert find.stop_reached(3) is False
    for test_number in (2, 3):
        assert find.add_test(test_number, make_batch((), gene_count=1)) == 0
        assert find.stop_reached(3) is False
    assert find.add_test(4, make_batch((), gene_count=1)) == 0
    assert find.tests_without_new == 3
    assert find.last_test_number == 4
    assert find.stop_reached(3) is True
    assert find.add_test(5, batch_of(region(6.0, (20,)))) == 1
    assert find.stop_reached(3) is False
    assert find.last_find_test == 5
    assert find.tests_without_new == 0


def test_limit_zero_disables_stop():
    find = tracker()
    assert find.add_test(1, batch_of(region(6.0, (0,)))) == 1
    for test_number in range(2, 12):
        find.add_test(test_number, make_batch((), gene_count=1))
    assert find.tests_without_new == 10
    assert find.stop_reached(0) is False
    with pytest.raises(ValueError):
        find.stop_reached(-1)


def test_test_numbers_must_increase():
    find = tracker()
    find.add_test(2, make_batch((), gene_count=1))
    with pytest.raises(ValueError):
        find.add_test(2, make_batch((), gene_count=1))
    with pytest.raises(ValueError):
        find.add_test(1, make_batch((), gene_count=1))


def test_state_small_and_rebuildable():
    find = tracker()
    find.add_test(1, batch_of(region(6.0, (0,))))
    find.add_test(2, batch_of(region(6.0, (2,))))
    state = find.snapshot()
    assert isinstance(state, NewFindState)
    assert len(state.finds.fr) == 1
    rebuilt = NewFindTracker.from_state(
        state,
        near_copy_max_steps=2,
        good_region_min_trades=400,
        seed_min_fr=5.0,
    )
    restored = rebuilt.snapshot()
    assert restored.last_find_test == state.last_find_test
    assert restored.tests_without_new == state.tests_without_new
    assert restored.last_test_number == state.last_test_number
    assert np.array_equal(restored.finds.genes, state.finds.genes)
    assert np.array_equal(restored.finds.fr, state.finds.fr)
    for number, batch in [
        (3, batch_of(region(6.0, (4,)))),
        (4, batch_of(region(6.0, (6,)))),
        (5, batch_of(region(7.0, (0,), mask=22))),
    ]:
        assert rebuilt.add_test(number, batch) == find.add_test(number, batch)
        assert rebuilt.tests_without_new == find.tests_without_new
        assert rebuilt.last_find_test == find.last_find_test
        assert rebuilt.last_test_number == find.last_test_number
    assert rebuilt.find_count == find.find_count
    assert np.array_equal(rebuilt.finds.fr, find.finds.fr)


def test_empty_finds_batch_has_stable_shape():
    find = tracker()
    empty = find.finds
    assert empty.genes.shape == (0, 0)
    assert empty.start.shape == (0,)


def slow_is_near(left, right, max_steps):
    return (
        left[1:4] == right[1:4]
        and (left[4] ^ right[4]).bit_count() <= 1
        and all(abs(a - b) <= max_steps for a, b in zip(left[0], right[0]))
    )


def test_random_tests_match_slow_reference():
    rng = np.random.default_rng(99)
    counted = 0
    skipped = 0
    for _ in range(40):
        gene_count = int(rng.integers(1, 5))
        max_steps = int(rng.integers(0, 4))
        find = tracker(near_copy_max_steps=max_steps)
        known = []
        for number in range(1, 31):
            rows = [
                region(
                    float(rng.choice([4.5, 5.0, 6.0, 8.0])),
                    tuple(int(value) for value in rng.integers(0, 14, gene_count)),
                    end=int(rng.choice([570, 600])),
                    mask=int(rng.integers(1, 32)),
                    trades=int(rng.choice([399, 400, 500])),
                )
                for _ in range(int(rng.integers(0, 9)))
            ]
            good = [row for row in rows if row[5] >= 400 and row[6] >= 5.0]
            good.sort(key=lambda row: (-row[6], -row[5], *row[1:5], row[0]))
            expected = 0
            for row in good:
                if any(slow_is_near(row, other, max_steps) for other in known):
                    skipped += 1
                else:
                    known.append(row)
                    expected += 1
            counted += expected
            assert find.add_test(number, make_batch(rows, gene_count)) == expected
        assert [tuple(row) for row in find.finds.genes.tolist()] == [
            row[0] for row in known
        ]
    assert counted > 100 and skipped > 100
