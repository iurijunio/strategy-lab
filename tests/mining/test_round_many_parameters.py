from dataclasses import fields

import numpy as np
import pytest
from numba import njit

from strategy_lab.mining.search import search_round
from strategy_lab.mining.search.cells import CellLayout
from strategy_lab.mining.regions.new_finds import NewFindState
from strategy_lab.mining.evaluation.prepared import prepare_round
from strategy_lab.mining.search.round_result import END_LIMIT
from strategy_lab.mining.planning.rounds import Gene, Round
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy

from round_support import probe_candles, probe_instrument, search_with


@njit(nogil=True)
def four_signal(open_, high, low, close, volume, tick, point, p1, p2, p3, p4):
    size = close.shape[0]
    long_ = np.zeros(size, dtype=np.bool_)
    short = np.zeros(size, dtype=np.bool_)
    level = p1 + p3 - 100 + p2 + p4
    for index in range(size):
        if close[index] == level:
            long_[index] = True
        elif close[index] == level + 100:
            short[index] = True
    return long_, short


def four_strategy():
    return Strategy(
        name="four_probe",
        label="Four probe",
        params=tuple(
            ParamSpec(
                name=f"p{index}",
                label=f"Param {index}",
                kind="signal",
                type="int",
                min=0,
                max=None,
                default=1,
                step=1,
                step_mode="fixed",
            )
            for index in range(1, 5)
        ),
        warmup=lambda values: 0,
        signal=four_signal,
    )


def four_round():
    genes = (
        Gene("p1", (100, 101, 102, 103)),
        Gene("p2", (0, 1)),
        Gene("p3", (100, 101, 102)),
        Gene("p4", (0, 2)),
        Gene("stop", (10000, 20000)),
        Gene("target", (2.0, 3.0)),
        Gene("window_start", ("09:00", "09:30")),
    )
    total = 1
    for gene in genes:
        total *= len(gene.values)
    return Round(
        timeframe="M1",
        direction="long",
        stop_type="points",
        target_type="stop_multiple",
        exit_mode="no_signal_exit",
        key="M1:long:points:stop_multiple:no_signal_exit",
        genes=genes,
        combinations=total,
    )


def four_prepared():
    return prepare_round(
        probe_candles(),
        four_strategy(),
        four_round(),
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=600,
        forced_close_time=600,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=SignalCache(0),
    )


def assert_array_equal(left, right, name):
    if left.dtype.kind == "f":
        assert np.array_equal(left, right, equal_nan=True), name
    else:
        assert np.array_equal(left, right), name


def assert_state_equal(left, right):
    assert left.last_find_test == right.last_find_test
    assert left.tests_without_new == right.tests_without_new
    assert left.last_test_number == right.last_test_number
    for name in (
        "genes",
        "start",
        "end",
        "close",
        "weekday_mask",
        "trades",
        "fr",
    ):
        assert_array_equal(getattr(left.finds, name), getattr(right.finds, name), name)


def assert_result_equal(left, right):
    for item in fields(type(left)):
        name = item.name
        if name == "elapsed_seconds":
            continue
        a = getattr(left, name)
        b = getattr(right, name)
        if isinstance(a, NewFindState):
            assert_state_equal(a, b)
        elif isinstance(a, np.ndarray):
            assert_array_equal(a, b, name)
        elif isinstance(a, float):
            assert a == b, name
        else:
            assert a == b, name


def assert_chunks_equal(left, right):
    assert len(left) == len(right)
    for first, second in zip(left, right):
        assert first.size == second.size
        for name in (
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
        ):
            assert_array_equal(getattr(first, name), getattr(second, name), name)


def test_many_parameters_one_and_sixteen_threads_exact(tmp_path):
    search = search_with(
        tmp_path,
        max_tests_per_round=50,
        max_tests_without_new=0,
        batch_size=16,
        good_region_min_fr=0.0001,
    )
    main_parameters = ("p1", "p3")
    prepared_one = four_prepared()
    layout = CellLayout.for_round(
        prepared_one.round_item,
        search,
        tuple(param.name for param in prepared_one.strategy.params),
        main_parameters=main_parameters,
    )
    assert layout.dims == (2, 1, 2, 1, 2, 2, 2)
    assert layout.cells == 32
    chunks_one = []
    result_one = search_round.run_round(
        prepared_one,
        search,
        cores=1,
        main_parameters=main_parameters,
        on_good_regions=chunks_one.append,
    )
    prepared_many = four_prepared()
    chunks_many = []
    result_many = search_round.run_round(
        prepared_many,
        search,
        cores=16,
        main_parameters=main_parameters,
        on_good_regions=chunks_many.append,
    )
    assert result_one.end_reason == END_LIMIT
    assert result_one.tests == 50
    assert result_one.total_cells == 32
    assert result_one.good_region_count > 0
    assert chunks_one
    assert_result_equal(result_one, result_many)
    assert_chunks_equal(chunks_one, chunks_many)
    with pytest.raises(ValueError):
        search_round.run_round(
            four_prepared(),
            search,
            cores=1,
            main_parameters=(),
        )
