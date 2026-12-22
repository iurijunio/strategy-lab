from dataclasses import dataclass

import numba
import numpy as np
from numba import njit
from numba.typed import Dict

from strategy_lab.mining.regions.region_batch import (
    RegionBatch,
    best_order,
    good_mask,
    hash_extend,
    hash_start,
    window_ids,
)

REASON_BEST_FR_BELOW_SEED_MIN = "best_fr_below_seed_min"


@dataclass(frozen=True, slots=True)
class Line:
    leader: int
    members: tuple[int, ...]
    median_fr: float
    best_fr: float
    member_count: int
    good_marker: bool
    to_scan: bool
    reason: str | None


@njit(nogil=True)
def _group(genes, windows, masks, order, max_steps, leader_of, table):
    size = genes.shape[0]
    gene_count = genes.shape[1]
    width = 2 * max_steps + 1
    next_row = np.empty(size, dtype=np.int64)
    max_mask = 0
    for row in range(size):
        if masks[row] > max_mask:
            max_mask = masks[row]
        key = hash_start(windows[row], masks[row])
        for column in range(gene_count):
            key = hash_extend(key, genes[row, column] // width)
        if key in table:
            next_row[row] = table[key]
        else:
            next_row[row] = -1
        table[key] = row
    mask_bits = 1
    while max_mask > 1:
        max_mask = max_mask >> 1
        mask_bits += 1
    taken = np.zeros(size, dtype=np.bool_)
    low = np.empty(gene_count, dtype=np.int64)
    high = np.empty(gene_count, dtype=np.int64)
    for position in range(order.shape[0]):
        leader = order[position]
        if taken[leader]:
            continue
        taken[leader] = True
        leader_of[leader] = leader
        total = 1
        for column in range(gene_count):
            value = genes[leader, column]
            low_bucket = (value - max_steps) // width
            if low_bucket < 0:
                low_bucket = 0
            high_bucket = (value + max_steps) // width
            if high_bucket - low_bucket > 1:
                high_bucket = low_bucket + 1
            low[column] = low_bucket
            high[column] = high_bucket
            if high_bucket != low_bucket:
                total *= 2
        for choice in range(mask_bits + 1):
            if choice == 0:
                mask_value = masks[leader]
            else:
                mask_value = masks[leader] ^ (np.int64(1) << np.int64(choice - 1))
            base = hash_start(windows[leader], mask_value)
            for combination in range(total):
                key = base
                code = combination
                for column in range(gene_count):
                    if high[column] != low[column]:
                        if code & 1:
                            bucket = high[column]
                        else:
                            bucket = low[column]
                        code >>= 1
                    else:
                        bucket = low[column]
                    key = hash_extend(key, bucket)
                if key in table:
                    candidate = table[key]
                    while candidate != -1:
                        if (
                            not taken[candidate]
                            and windows[candidate] == windows[leader]
                        ):
                            difference = masks[candidate] ^ masks[leader]
                            if (difference & (difference - 1)) == 0:
                                matched = True
                                for column in range(gene_count):
                                    delta = (
                                        genes[candidate, column] - genes[leader, column]
                                    )
                                    if delta > max_steps or delta < -max_steps:
                                        matched = False
                                        break
                                if matched:
                                    taken[candidate] = True
                                    leader_of[candidate] = leader
                        candidate = next_row[candidate]


def build_lines(
    batch: RegionBatch,
    *,
    near_copy_max_steps: int,
    good_region_min_trades: int,
    good_region_min_fr: float,
    good_marker_min_members: int,
    seed_min_fr: float,
) -> tuple[Line, ...]:
    if near_copy_max_steps < 0:
        raise ValueError("near_copy_max_steps must not be negative")
    if good_marker_min_members < 1:
        raise ValueError("good_marker_min_members must be at least 1")
    if seed_min_fr <= 0:
        raise ValueError("seed_min_fr must be positive")
    size = batch.size
    if size == 0:
        return ()
    good = good_mask(batch, good_region_min_trades, good_region_min_fr)
    bad_count = int(size - int(good.sum()))
    if bad_count:
        raise ValueError(f"{bad_count} regions are not good regions")
    order = best_order(batch)
    rank = np.empty(size, dtype=np.int64)
    rank[order] = np.arange(size, dtype=np.int64)
    windows = window_ids(batch.start, batch.end, batch.close)
    leader_of = np.empty(size, dtype=np.int64)
    table = Dict.empty(key_type=numba.int64, value_type=numba.int64)
    _group(
        batch.genes,
        windows,
        batch.weekday_mask,
        order,
        int(near_copy_max_steps),
        leader_of,
        table,
    )
    groups = {}
    ordered_groups = []
    for row in order:
        row = int(row)
        leader = int(leader_of[row])
        members = groups.get(leader)
        if members is None:
            members = []
            groups[leader] = members
            ordered_groups.append((leader, members))
        members.append(row)
    built = []
    fr = batch.fr
    for leader, members in ordered_groups:
        count = len(members)
        values = sorted(float(fr[row]) for row in members)
        middle = count // 2
        if count % 2:
            median_fr = values[middle]
        else:
            median_fr = (values[middle - 1] + values[middle]) / 2.0
        best_fr = float(fr[leader])
        to_scan = bool(best_fr >= seed_min_fr)
        line = Line(
            leader=leader,
            members=tuple(members),
            median_fr=median_fr,
            best_fr=best_fr,
            member_count=count,
            good_marker=bool(count >= good_marker_min_members),
            to_scan=to_scan,
            reason=None if to_scan else REASON_BEST_FR_BELOW_SEED_MIN,
        )
        built.append((int(rank[leader]), line))
    built.sort(key=lambda item: (-item[1].median_fr, -item[1].best_fr, item[0]))
    return tuple(line for _, line in built)
