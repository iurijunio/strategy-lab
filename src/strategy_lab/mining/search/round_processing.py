from itertools import product

import numpy as np

from strategy_lab.mining.planning.genes import decode_solution
from strategy_lab.mining.search.round_result import (
    END_STOPPED_BY_CALLER,
    BatchProgress,
)
from strategy_lab.mining.search.round_regions import combine_chunks


def rows_for_solutions(layout, round_item, solutions):
    positions_list = []
    measures = []
    for solution in solutions:
        positions = decode_solution(round_item.genes, solution)
        positions_list.append(positions)
        measures.append(layout.measures(positions))
    return positions_list, np.asarray(measures, dtype=np.float64)


def classify_rows(state, positions_list):
    rows = []
    new_items = []
    local = set()
    for index, positions in enumerate(positions_list):
        key = tuple(positions)
        if key in state.scores or key in local:
            rows.append((index, positions, key, None))
        else:
            local.add(key)
            slot = len(new_items)
            new_items.append((index, positions, key))
            rows.append((index, positions, key, slot))
    return rows, new_items


def process_batch(
    state,
    rows,
    new_items,
    new_results,
    scheduler,
    measures,
    on_good_regions,
    on_batch,
):
    chunks = []
    batch_tests = 0
    batch_finds = 0
    duplicates = sum(1 for row in rows if row[3] is None)
    new_by_key = {item[2]: new_results[slot] for slot, item in enumerate(new_items)}
    row_scores = np.empty(len(rows), dtype=np.float64)
    for index, (_, _, key, _) in enumerate(rows):
        if key in state.scores:
            row_scores[index] = state.scores[key]
        else:
            row_scores[index] = new_by_key[key].score
    stopped = False
    for result_index, item in enumerate(new_items):
        if stopped or state.stop_reason is not None:
            break
        _, positions, key = item
        result = new_results[result_index]
        finds = state.add_test(positions, key, result, chunks)
        batch_tests += 1
        batch_finds += finds
        reason = state.stop_after_test()
        if reason is not None:
            state.stop_reason = reason
            stopped = True
    state.batches += 1
    if scheduler is not None and not stopped:
        scheduler.tell(row_scores, measures)
    chunk = combine_chunks(chunks)
    if chunk is not None and chunk.size and on_good_regions is not None:
        on_good_regions(chunk)
    progress = BatchProgress(
        batch_number=state.batches,
        tests=state.tests,
        discarded_tests=state.discarded,
        batch_tests=batch_tests,
        batch_repeats=duplicates,
        batch_finds=batch_finds,
        find_count=state.tracker.find_count,
        tests_without_new=state.tracker.tests_without_new,
        last_find_test=state.tracker.last_find_test,
    )
    if on_batch is not None and on_batch(progress) and state.stop_reason is None:
        state.stop_reason = END_STOPPED_BY_CALLER
    return len(new_items) == 0


def exhaustive_batches(round_item, batch_size):
    ranges = [range(len(gene.values)) for gene in round_item.genes]
    batch = []
    for positions in product(*ranges):
        batch.append(tuple(positions))
        if len(batch) >= batch_size:
            yield batch
            batch = []
    if batch:
        yield batch
