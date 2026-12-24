import threading
import time
from itertools import product
from types import SimpleNamespace

import numpy as np

from strategy_lab.mining.search import search_round
from strategy_lab.mining.search.cells import CellLayout
from strategy_lab.mining.evaluation.evaluation import TestResult
from strategy_lab.mining.search.guided import build_guided as real_build_guided
from strategy_lab.mining.search.round_result import (
    END_EVERY_COMBINATION,
    END_LIMIT,
    END_NO_NEW_FIND,
    END_STOPPED_BY_CALLER,
)

from round_support import make_prepared, score_of, search_with


def make_fake(calls, lock=None, fail_on=None, delay=0.0):
    def fake(prepared, positions):
        if lock is None:
            calls.append(positions)
        else:
            with lock:
                calls.append(positions)
        if delay:
            time.sleep(delay)
        if fail_on is not None and positions == fail_on:
            raise ValueError("boom in test")
        return TestResult(
            discarded=True,
            bound=0,
            score=score_of(positions),
            regions=None,
            trades=None,
            best=None,
        )

    return fake


class FakeArchive:
    def __len__(self):
        return 0


def encode_positions(prepared, positions):
    return [
        (position + 0.5) / len(gene.values)
        for position, gene in zip(positions, prepared.round_item.genes)
    ]


class OrderedScheduler:
    def __init__(self, prepared, search):
        self.prepared = prepared
        self.batch_size = int(search.batch_size)
        self.positions = list(
            product(*(range(len(gene.values)) for gene in prepared.round_item.genes))
        )
        self.cursor = 0
        self.told = []

    def ask(self):
        chunk = self.positions[self.cursor : self.cursor + self.batch_size]
        self.cursor += len(chunk)
        return np.asarray(
            [encode_positions(self.prepared, item) for item in chunk],
            dtype=np.float64,
        )

    def tell(self, objective, measures):
        self.told.append((np.asarray(objective).copy(), np.asarray(measures).copy()))


class ScriptedScheduler:
    def __init__(self, prepared, batches):
        self.prepared = prepared
        self.batches = batches
        self.cursor = 0
        self.told = []

    def ask(self):
        batch = self.batches[self.cursor]
        self.cursor += 1
        return np.asarray(
            [encode_positions(self.prepared, item) for item in batch],
            dtype=np.float64,
        )

    def tell(self, objective, measures):
        self.told.append((np.asarray(objective).copy(), np.asarray(measures).copy()))


def guided_for(prepared, search, scheduler):
    layout = CellLayout.for_round(
        prepared.round_item,
        search,
        tuple(param.name for param in prepared.strategy.params),
        main_parameters=(),
    )
    return SimpleNamespace(
        scheduler=scheduler,
        archive=FakeArchive(),
        layout=layout,
    )


def ordered_guided(prepared, search):
    return guided_for(prepared, search, OrderedScheduler(prepared, search))


def test_exhaustive_all_combinations_fixed_order_without_pyribs(tmp_path, monkeypatch):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=100,
        max_tests_without_new=0,
        batch_size=5,
    )
    calls = []
    progress = []
    monkeypatch.setattr(search_round, "evaluate_test", make_fake(calls))

    def no_guided(*args, **kwargs):
        raise AssertionError("guided search must not be used")

    monkeypatch.setattr(search_round, "build_guided", no_guided)
    result = search_round.run_round(
        prepared,
        search,
        cores=1,
        on_batch=progress.append,
    )
    expected = [
        tuple(positions)
        for positions in product(
            *(range(len(gene.values)) for gene in prepared.round_item.genes)
        )
    ]
    assert calls == expected
    assert result.end_reason == END_EVERY_COMBINATION
    assert result.tests == 24
    assert result.discarded_tests == 24
    assert result.best_score == max(score_of(item) for item in expected)
    assert result.batches == 5
    assert len(progress) == 5
    assert progress[-1].tests == 24
    assert result.occupied_cells == 16
    assert result.total_cells == 16


def test_guided_one_and_eight_threads_identical_and_no_repeats(tmp_path, monkeypatch):
    search = search_with(
        tmp_path,
        max_tests_per_round=10,
        max_tests_without_new=0,
        batch_size=8,
    )
    lock = threading.Lock()
    outcomes = []
    for cores in (1, 8):
        calls = []
        monkeypatch.setattr(
            search_round,
            "evaluate_test",
            make_fake(calls, lock=lock, delay=0.001 if cores > 1 else 0.0),
        )
        result = search_round.run_round(make_prepared(), search, cores=cores)
        outcomes.append((result, calls))
    single, single_calls = outcomes[0]
    parallel, parallel_calls = outcomes[1]
    assert len(single_calls) == len(set(single_calls))
    assert len(parallel_calls) == len(set(parallel_calls))
    for name in (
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
    ):
        assert getattr(single, name) == getattr(parallel, name), name
    assert single.end_reason == END_LIMIT
    assert single.tests == 10
    assert single.discarded_tests == 10
    assert single.tests_without_new == 10
    assert single.last_find_test is None


def test_limit_in_middle_of_batch_drops_rest(tmp_path, monkeypatch):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=10,
        max_tests_without_new=0,
        batch_size=8,
    )
    calls = []
    progress = []
    guided = ordered_guided(prepared, search)
    monkeypatch.setattr(
        search_round,
        "build_guided",
        lambda *args, **kwargs: guided,
    )
    monkeypatch.setattr(search_round, "evaluate_test", make_fake(calls))
    result = search_round.run_round(
        prepared,
        search,
        cores=1,
        on_batch=progress.append,
    )
    assert result.end_reason == END_LIMIT
    assert result.tests == 10
    assert result.discarded_tests == 10
    assert result.best_score == max(score_of(item) for item in calls[:10])
    assert len(calls) == 16
    assert len(guided.scheduler.told) == 1
    assert result.occupied_cells == 8
    assert progress[-1].tests == 10
    assert result.tests_without_new == 10


def test_early_stop_without_new_find_drops_rest(tmp_path, monkeypatch):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=100,
        max_tests_without_new=3,
        batch_size=8,
    )
    calls = []
    guided = ordered_guided(prepared, search)
    monkeypatch.setattr(
        search_round,
        "build_guided",
        lambda *args, **kwargs: guided,
    )
    monkeypatch.setattr(search_round, "evaluate_test", make_fake(calls))
    result = search_round.run_round(prepared, search, cores=1)
    assert result.end_reason == END_NO_NEW_FIND
    assert result.tests == 3
    assert result.discarded_tests == 3
    assert result.tests_without_new == 3
    assert result.last_find_test is None
    assert result.best_score == max(score_of(item) for item in calls[:3])
    assert len(calls) == 8
    assert len(guided.scheduler.told) == 0
    assert result.occupied_cells == 3


def comparable_result(result):
    return (
        result.round_key,
        result.end_reason,
        result.tests,
        result.discarded_tests,
        result.best_score,
        result.sharpe_count,
        result.sharpe_mean,
        result.sharpe_variance,
        result.sharpe_best,
        result.regions_evaluated,
        result.tests_with_good_region,
        result.good_region_count,
        result.stored_region_count,
        result.last_find_test,
        result.find_count,
        result.tests_without_new,
        result.new_find_state.last_find_test,
        result.new_find_state.tests_without_new,
        result.new_find_state.last_test_number,
        result.new_find_state.finds.size,
        result.occupied_cells,
        result.total_cells,
        result.batches,
    )


def test_middle_batch_stops_one_and_four_threads_equal(tmp_path, monkeypatch):
    cases = (
        (
            {"max_tests_per_round": 10, "max_tests_without_new": 0},
            END_LIMIT,
            10,
            8,
            1,
        ),
        (
            {"max_tests_per_round": 100, "max_tests_without_new": 3},
            END_NO_NEW_FIND,
            3,
            3,
            0,
        ),
    )
    for changes, reason, tests, occupied, told in cases:
        outcomes = []
        for cores in (1, 4):
            prepared = make_prepared()
            search = search_with(tmp_path, batch_size=8, **changes)
            guided = ordered_guided(prepared, search)
            lock = threading.Lock()
            calls = []
            monkeypatch.setattr(
                search_round,
                "build_guided",
                lambda *args, _guided=guided, **kwargs: _guided,
            )
            monkeypatch.setattr(
                search_round,
                "evaluate_test",
                make_fake(calls, lock=lock),
            )
            result = search_round.run_round(prepared, search, cores=cores)
            assert result.end_reason == reason
            assert result.tests == tests
            assert result.occupied_cells == occupied
            assert len(guided.scheduler.told) == told
            outcomes.append(comparable_result(result))
        assert outcomes[0] == outcomes[1]


def test_guided_test_ending_between_batches_occupied_matches_archive(
    tmp_path, monkeypatch
):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=10,
        max_tests_without_new=0,
        batch_size=4,
    )
    captured = {}

    def capture_build(prepared_arg, search_arg, **kwargs):
        guided = real_build_guided(prepared_arg, search_arg, **kwargs)
        captured["archive"] = guided.archive
        return guided

    calls = []
    monkeypatch.setattr(search_round, "build_guided", capture_build)
    monkeypatch.setattr(search_round, "evaluate_test", make_fake(calls))
    progress = []

    def on_batch(item):
        progress.append(item)
        return len(progress) == 1

    result = search_round.run_round(
        prepared,
        search,
        cores=1,
        on_batch=on_batch,
    )
    assert result.end_reason == END_STOPPED_BY_CALLER
    assert result.tests == len(calls)
    assert result.occupied_cells == len(captured["archive"])
    assert len(captured["archive"]) > 0


def test_no_new_find_wins_over_limit_on_same_test(tmp_path, monkeypatch):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=3,
        max_tests_without_new=3,
        batch_size=8,
    )
    guided = ordered_guided(prepared, search)
    calls = []
    monkeypatch.setattr(search_round, "build_guided", lambda *args, **kwargs: guided)
    monkeypatch.setattr(search_round, "evaluate_test", make_fake(calls))
    result = search_round.run_round(prepared, search, cores=1)
    assert result.tests == 3
    assert result.tests_without_new == 3
    assert result.end_reason == END_NO_NEW_FIND


def test_repeated_combinations_are_skipped_and_told_known_score(tmp_path, monkeypatch):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=10,
        max_tests_without_new=0,
        batch_size=4,
    )
    a = (0, 0, 0, 0)
    b = (0, 0, 0, 1)
    c = (0, 1, 0, 0)
    d = (1, 0, 0, 0)
    scheduler = ScriptedScheduler(prepared, [[a, a, b, a], [b, c, c, d]])
    guided = guided_for(prepared, search, scheduler)
    calls = []
    progress = []
    monkeypatch.setattr(search_round, "build_guided", lambda *args, **kwargs: guided)
    monkeypatch.setattr(search_round, "evaluate_test", make_fake(calls))
    result = search_round.run_round(
        prepared,
        search,
        cores=1,
        on_batch=lambda item: (progress.append(item), len(progress) == 2)[1],
    )
    assert result.end_reason == END_STOPPED_BY_CALLER
    assert result.tests == 4
    assert result.batches == 2
    assert calls == [a, b, c, d]
    assert len(scheduler.told) == 2
    first_scores, first_measures = scheduler.told[0]
    second_scores, second_measures = scheduler.told[1]
    assert first_scores.tolist() == [
        score_of(a),
        score_of(a),
        score_of(b),
        score_of(a),
    ]
    assert second_scores.tolist() == [
        score_of(b),
        score_of(c),
        score_of(c),
        score_of(d),
    ]
    layout = guided.layout
    assert first_measures.shape == (4, 4)
    assert second_measures.shape == (4, 4)
    for row, positions in zip(first_measures, [a, a, b, a]):
        assert tuple(row) == tuple(float(v) for v in layout.measure(positions))
    for row, positions in zip(second_measures, [b, c, c, d]):
        assert tuple(row) == tuple(float(v) for v in layout.measure(positions))
