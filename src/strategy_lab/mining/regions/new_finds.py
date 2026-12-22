from dataclasses import dataclass

import numba
import numpy as np
from numba.typed import Dict

from strategy_lab.mining.regions.region_batch import (
    RegionBatch,
    best_order,
    insert_finds,
    process_test,
)


@dataclass(frozen=True, slots=True)
class NewFindState:
    finds: RegionBatch
    last_find_test: int | None
    tests_without_new: int
    last_test_number: int | None


class _FindArrays:
    def __init__(self, gene_count):
        self.gene_count = int(gene_count)
        self.count = 0
        self.capacity = 16
        self.genes = np.empty((self.capacity, self.gene_count), dtype=np.int64)
        self.start = np.empty(self.capacity, dtype=np.int64)
        self.end = np.empty(self.capacity, dtype=np.int64)
        self.close = np.empty(self.capacity, dtype=np.int64)
        self.weekday_mask = np.empty(self.capacity, dtype=np.int64)
        self.trades = np.empty(self.capacity, dtype=np.int64)
        self.fr = np.empty(self.capacity, dtype=np.float64)
        self.windows = np.empty(self.capacity, dtype=np.int64)
        self.next_row = np.empty(self.capacity, dtype=np.int64)

    def ensure(self, size):
        if size <= self.capacity:
            return
        capacity = self.capacity
        while capacity < size:
            capacity *= 2
        genes = np.empty((capacity, self.gene_count), dtype=np.int64)
        genes[: self.count] = self.genes[: self.count]
        self.genes = genes
        for name in (
            "start",
            "end",
            "close",
            "weekday_mask",
            "trades",
            "fr",
            "windows",
            "next_row",
        ):
            old = getattr(self, name)
            new = np.empty(capacity, dtype=old.dtype)
            new[: self.count] = old[: self.count]
            setattr(self, name, new)
        self.capacity = capacity

    def batch(self):
        count = self.count
        return RegionBatch(
            genes=self.genes[:count].copy(),
            start=self.start[:count].copy(),
            end=self.end[:count].copy(),
            close=self.close[:count].copy(),
            weekday_mask=self.weekday_mask[:count].copy(),
            trades=self.trades[:count].copy(),
            fr=self.fr[:count].copy(),
        )


def _subset(batch, rows):
    if rows.size == batch.size:
        return batch
    return RegionBatch(
        genes=batch.genes[rows],
        start=batch.start[rows],
        end=batch.end[rows],
        close=batch.close[rows],
        weekday_mask=batch.weekday_mask[rows],
        trades=batch.trades[rows],
        fr=batch.fr[rows],
    )


class NewFindTracker:
    def __init__(
        self,
        *,
        near_copy_max_steps: int,
        good_region_min_trades: int,
        seed_min_fr: float,
    ):
        if near_copy_max_steps < 0:
            raise ValueError("near_copy_max_steps must not be negative")
        if good_region_min_trades < 1:
            raise ValueError("good_region_min_trades must be at least 1")
        if seed_min_fr <= 0:
            raise ValueError("seed_min_fr must be positive")
        self.near_copy_max_steps = int(near_copy_max_steps)
        self.good_region_min_trades = int(good_region_min_trades)
        self.seed_min_fr = float(seed_min_fr)
        self._gene_count = None
        self._store = None
        self._table = None
        self._window_map = {}
        self._mask_bits = 1
        self._tests_without_new = 0
        self._last_find_test = None
        self._last_test_number = None

    def _ensure_shape(self, gene_count):
        gene_count = int(gene_count)
        if self._gene_count is None:
            self._gene_count = gene_count
            self._store = _FindArrays(gene_count)
            self._table = Dict.empty(key_type=numba.int64, value_type=numba.int64)
        elif gene_count != self._gene_count:
            raise ValueError("gene count changed between tests")

    def _window_ids_for(self, batch, rows):
        identifiers = np.empty(rows.size, dtype=np.int64)
        mapping = self._window_map
        for position in range(rows.size):
            row = int(rows[position])
            key = (
                int(batch.start[row]),
                int(batch.end[row]),
                int(batch.close[row]),
            )
            identifier = mapping.get(key)
            if identifier is None:
                identifier = len(mapping)
                mapping[key] = identifier
            identifiers[position] = identifier
        return identifiers

    @property
    def find_count(self):
        return 0 if self._store is None else self._store.count

    @property
    def tests_without_new(self):
        return self._tests_without_new

    @property
    def last_find_test(self):
        return self._last_find_test

    @property
    def last_test_number(self):
        return self._last_test_number

    def stop_reached(self, max_tests_without_new):
        if max_tests_without_new < 0:
            raise ValueError("max_tests_without_new must not be negative")
        if max_tests_without_new == 0:
            return False
        return self._tests_without_new >= max_tests_without_new

    def add_test(self, test_number, batch):
        if isinstance(test_number, bool) or not isinstance(
            test_number, (int, np.integer)
        ):
            raise ValueError("test_number must be an integer")
        test_number = int(test_number)
        if self._last_test_number is not None:
            if test_number <= self._last_test_number:
                raise ValueError("test numbers must strictly increase")
        if batch.size:
            self._ensure_shape(batch.genes.shape[1])
        eligible = (
            (batch.trades >= self.good_region_min_trades)
            & (batch.fr >= self.seed_min_fr)
            & np.isfinite(batch.fr)
        )
        rows = np.flatnonzero(eligible)
        new_finds = 0
        if rows.size:
            chosen = _subset(batch, rows)
            order = best_order(chosen)
            windows = self._window_ids_for(chosen, np.arange(chosen.size))
            store = self._store
            store.ensure(store.count + chosen.size)
            max_mask = int(chosen.weekday_mask.max()) if chosen.size else 0
            if max_mask:
                bits = max_mask.bit_length()
                if bits > self._mask_bits:
                    self._mask_bits = bits
            new_finds = int(
                process_test(
                    chosen.genes,
                    chosen.start,
                    chosen.end,
                    chosen.close,
                    chosen.weekday_mask,
                    chosen.trades,
                    chosen.fr,
                    windows,
                    order,
                    self.near_copy_max_steps,
                    self._mask_bits,
                    self._table,
                    store.next_row,
                    store.genes,
                    store.start,
                    store.end,
                    store.close,
                    store.weekday_mask,
                    store.trades,
                    store.fr,
                    store.windows,
                    store.count,
                )
            )
            store.count += new_finds
        self._last_test_number = test_number
        if new_finds:
            self._last_find_test = test_number
            self._tests_without_new = 0
        else:
            self._tests_without_new += 1
        return new_finds

    @property
    def finds(self):
        return self.snapshot().finds

    def snapshot(self):
        if self._store is None:
            finds = RegionBatch(
                genes=np.empty((0, 0), dtype=np.int64),
                start=np.empty(0, dtype=np.int64),
                end=np.empty(0, dtype=np.int64),
                close=np.empty(0, dtype=np.int64),
                weekday_mask=np.empty(0, dtype=np.int64),
                trades=np.empty(0, dtype=np.int64),
                fr=np.empty(0, dtype=np.float64),
            )
        else:
            finds = self._store.batch()
        return NewFindState(
            finds=finds,
            last_find_test=self._last_find_test,
            tests_without_new=self._tests_without_new,
            last_test_number=self._last_test_number,
        )

    @classmethod
    def from_state(
        cls,
        state,
        *,
        near_copy_max_steps,
        good_region_min_trades,
        seed_min_fr,
    ):
        tracker = cls(
            near_copy_max_steps=near_copy_max_steps,
            good_region_min_trades=good_region_min_trades,
            seed_min_fr=seed_min_fr,
        )
        finds = state.finds
        tracker._last_find_test = state.last_find_test
        tracker._tests_without_new = int(state.tests_without_new)
        tracker._last_test_number = state.last_test_number
        gene_count = finds.genes.shape[1]
        if gene_count > 0:
            tracker._ensure_shape(gene_count)
            store = tracker._store
            count = finds.size
            if count:
                store.ensure(count)
                store.genes[:count] = finds.genes
                store.start[:count] = finds.start
                store.end[:count] = finds.end
                store.close[:count] = finds.close
                store.weekday_mask[:count] = finds.weekday_mask
                store.trades[:count] = finds.trades
                store.fr[:count] = finds.fr
                store.windows[:count] = tracker._window_ids_for(finds, np.arange(count))
                store.count = count
                max_mask = int(finds.weekday_mask.max())
                if max_mask:
                    tracker._mask_bits = max(1, max_mask.bit_length())
                insert_finds(
                    tracker._table,
                    store.next_row,
                    store.genes,
                    store.windows,
                    store.weekday_mask,
                    count,
                    tracker.near_copy_max_steps,
                )
        return tracker
