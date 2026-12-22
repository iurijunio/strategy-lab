from dataclasses import dataclass

import numpy as np
from numba import njit

HASH_SEED = np.int64(1469598103934665603)
HASH_MULT = np.int64(1099511628211)


@dataclass(frozen=True, slots=True)
class RegionBatch:
    genes: np.ndarray
    start: np.ndarray
    end: np.ndarray
    close: np.ndarray
    weekday_mask: np.ndarray
    trades: np.ndarray
    fr: np.ndarray

    def __post_init__(self):
        genes = np.asarray(self.genes, dtype=np.int64)
        if genes.ndim != 2:
            raise ValueError("genes must be a two-dimensional array")
        size = genes.shape[0]
        for name in ("start", "end", "close", "weekday_mask", "trades"):
            array = np.asarray(getattr(self, name), dtype=np.int64)
            if array.ndim != 1 or array.shape[0] != size:
                raise ValueError(
                    f"{name} must be a one-dimensional array of length {size}"
                )
            object.__setattr__(self, name, array)
        fr = np.asarray(self.fr, dtype=np.float64)
        if fr.ndim != 1 or fr.shape[0] != size:
            raise ValueError(f"fr must be a one-dimensional array of length {size}")
        object.__setattr__(self, "genes", genes)
        object.__setattr__(self, "fr", fr)

    @property
    def size(self):
        return int(self.genes.shape[0])


def best_order(batch):
    if batch.size == 0:
        return np.empty(0, dtype=np.int64)
    keys = [
        batch.genes[:, column] for column in range(batch.genes.shape[1] - 1, -1, -1)
    ]
    keys.extend(
        (
            batch.weekday_mask,
            batch.close,
            batch.end,
            batch.start,
            -batch.trades,
            -batch.fr,
        )
    )
    return np.lexsort(tuple(keys))


def good_mask(batch, good_region_min_trades, good_region_min_fr):
    return (
        (batch.trades >= good_region_min_trades)
        & (batch.fr >= good_region_min_fr)
        & np.isfinite(batch.fr)
    )


def window_ids(start, end, close):
    size = int(start.shape[0])
    if size == 0:
        return np.empty(0, dtype=np.int64)
    order = np.lexsort((close, end, start))
    sorted_start = start[order]
    sorted_end = end[order]
    sorted_close = close[order]
    changed = np.empty(size, dtype=np.bool_)
    changed[0] = True
    changed[1:] = (
        (sorted_start[1:] != sorted_start[:-1])
        | (sorted_end[1:] != sorted_end[:-1])
        | (sorted_close[1:] != sorted_close[:-1])
    )
    ids = np.empty(size, dtype=np.int64)
    ids[order] = np.cumsum(changed) - 1
    return ids


@njit(nogil=True)
def hash_start(window_id, mask):
    value = HASH_SEED
    value = (value ^ np.int64(window_id)) * HASH_MULT
    value = (value ^ np.int64(mask)) * HASH_MULT
    return value


@njit(nogil=True)
def hash_extend(value, field):
    return (value ^ np.int64(field)) * HASH_MULT


@njit(nogil=True)
def insert_finds(table, next_row, genes, windows, masks, count, max_steps):
    width = 2 * max_steps + 1
    gene_count = genes.shape[1]
    for row in range(count):
        key = hash_start(windows[row], masks[row])
        for column in range(gene_count):
            key = hash_extend(key, genes[row, column] // width)
        if key in table:
            next_row[row] = table[key]
        else:
            next_row[row] = -1
        table[key] = row


@njit(nogil=True)
def process_test(
    genes,
    start,
    end,
    close,
    masks,
    trades,
    fr,
    windows,
    order,
    max_steps,
    mask_bits,
    table,
    next_row,
    store_genes,
    store_start,
    store_end,
    store_close,
    store_masks,
    store_trades,
    store_fr,
    store_windows,
    count,
):
    gene_count = genes.shape[1]
    width = 2 * max_steps + 1
    low = np.empty(gene_count, dtype=np.int64)
    high = np.empty(gene_count, dtype=np.int64)
    added = 0
    for position in range(order.shape[0]):
        row = order[position]
        window_id = windows[row]
        mask = masks[row]
        total = 1
        for column in range(gene_count):
            value = genes[row, column]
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
        found = False
        for choice in range(mask_bits + 1):
            if choice == 0:
                mask_value = mask
            else:
                mask_value = mask ^ (np.int64(1) << np.int64(choice - 1))
            base = hash_start(window_id, mask_value)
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
                        if store_windows[candidate] == window_id:
                            difference = store_masks[candidate] ^ mask
                            if (difference & (difference - 1)) == 0:
                                matched = True
                                for column in range(gene_count):
                                    delta = (
                                        store_genes[candidate, column]
                                        - genes[row, column]
                                    )
                                    if delta > max_steps or delta < -max_steps:
                                        matched = False
                                        break
                                if matched:
                                    found = True
                                    break
                        candidate = next_row[candidate]
                    if found:
                        break
            if found:
                break
        if not found:
            target = count + added
            for column in range(gene_count):
                store_genes[target, column] = genes[row, column]
            store_start[target] = start[row]
            store_end[target] = end[row]
            store_close[target] = close[row]
            store_masks[target] = mask
            store_trades[target] = trades[row]
            store_fr[target] = fr[row]
            store_windows[target] = window_id
            key = hash_start(window_id, mask)
            for column in range(gene_count):
                key = hash_extend(key, genes[row, column] // width)
            if key in table:
                next_row[target] = table[key]
            else:
                next_row[target] = -1
            table[key] = target
            added += 1
    return added
