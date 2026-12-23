from concurrent.futures import ThreadPoolExecutor
import time

import numpy as np

from strategy_lab.mining.search.cells import CellLayout
from strategy_lab.mining.evaluation.evaluation import evaluate_test
from strategy_lab.mining.search.guided import build_guided
from strategy_lab.mining.regions.new_finds import NewFindTracker
from strategy_lab.mining.evaluation.precompile import precompile_round
from strategy_lab.mining.search.round_processing import (
    classify_rows,
    exhaustive_batches,
    process_batch,
    rows_for_solutions,
)
from strategy_lab.mining.search.round_result import (
    END_EVERY_COMBINATION,
    END_ONLY_REPEATS,
    RoundResult,
)
from strategy_lab.mining.search.round_state import RoundState

MAX_REPEAT_BATCHES = 10


def _evaluate(prepared, positions, pool):
    if not positions:
        return []
    if pool is None:
        return [evaluate_test(prepared, item) for item in positions]
    futures = [pool.submit(evaluate_test, prepared, item) for item in positions]
    try:
        return [future.result() for future in futures]
    except BaseException:
        for future in futures:
            future.cancel()
        raise


def _guided_loop(state, guided, pool, on_good_regions, on_batch):
    scheduler = guided.scheduler
    layout = guided.layout
    repeats = 0
    while state.stop_reason is None:
        solutions = scheduler.ask()
        positions_list, measures = rows_for_solutions(
            layout, state.round_item, solutions
        )
        rows, new_items = classify_rows(state, positions_list)
        new_positions = [item[1] for item in new_items]
        new_results = _evaluate(state.prepared, new_positions, pool)
        all_duplicates = process_batch(
            state,
            rows,
            new_items,
            new_results,
            scheduler,
            measures,
            on_good_regions,
            on_batch,
        )
        if state.stop_reason is not None:
            break
        if all_duplicates:
            repeats += 1
            if repeats >= MAX_REPEAT_BATCHES:
                state.stop_reason = END_ONLY_REPEATS
        else:
            repeats = 0


def _exhaustive_loop(state, pool, on_good_regions, on_batch):
    for positions_list in exhaustive_batches(
        state.round_item, int(state.search.batch_size)
    ):
        if state.stop_reason is not None:
            break
        rows, new_items = classify_rows(state, positions_list)
        new_positions = [item[1] for item in new_items]
        new_results = _evaluate(state.prepared, new_positions, pool)
        measures = np.asarray(
            [state.layout.measures(item) for item in positions_list],
            dtype=np.float64,
        )
        process_batch(
            state,
            rows,
            new_items,
            new_results,
            None,
            measures,
            on_good_regions,
            on_batch,
        )


def run_round(
    prepared,
    search,
    *,
    cores=1,
    main_parameters=(),
    on_batch=None,
    on_good_regions=None,
    pool=None,
):
    if type(cores) is not int or cores < 1:
        raise ValueError("cores must be an integer one or more")
    if int(search.good_region_min_trades) != int(prepared.good_region_min_trades):
        raise ValueError("search.good_region_min_trades must match the prepared round")
    started = time.perf_counter()
    param_names = tuple(param.name for param in prepared.strategy.params)
    precompile_round(prepared)
    tracker = NewFindTracker(
        near_copy_max_steps=search.near_copy_max_steps,
        good_region_min_trades=search.good_region_min_trades,
        seed_min_fr=search.seed_min_fr,
    )
    layout = CellLayout.for_round(
        prepared.round_item,
        search,
        param_names,
        main_parameters=main_parameters,
    )
    guided = None
    if int(prepared.round_item.combinations) > int(search.max_tests_per_round):
        guided = build_guided(prepared, search, main_parameters=main_parameters)
        layout = guided.layout
    state = RoundState(prepared, search, layout, tracker)
    external_pool = pool is not None
    if pool is None and cores > 1:
        pool = ThreadPoolExecutor(max_workers=cores)
    try:
        if guided is None:
            _exhaustive_loop(state, pool, on_good_regions, on_batch)
        else:
            _guided_loop(state, guided, pool, on_good_regions, on_batch)
        if state.stop_reason is None:
            state.stop_reason = END_EVERY_COMBINATION
        occupied = len(state.cells)
        new_state = tracker.snapshot()
        mean, variance, best_sharpe = state.sharpe_snapshot()
        return RoundResult(
            round_key=prepared.round_item.key,
            end_reason=state.stop_reason,
            tests=state.tests,
            discarded_tests=state.discarded,
            best_score=state.best_score,
            sharpe_count=state.sharpe_count,
            sharpe_mean=mean,
            sharpe_variance=variance,
            sharpe_best=best_sharpe,
            regions_evaluated=state.regions_evaluated,
            tests_with_good_region=state.tests_with_good,
            good_region_count=state.good_count,
            stored_region_count=state.stored_count,
            last_find_test=tracker.last_find_test,
            find_count=tracker.find_count,
            tests_without_new=tracker.tests_without_new,
            new_find_state=new_state,
            occupied_cells=occupied,
            total_cells=layout.cells,
            batches=state.batches,
            elapsed_seconds=time.perf_counter() - started,
        )
    finally:
        if not external_pool and pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
