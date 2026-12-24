from dataclasses import dataclass

import numpy as np

from strategy_lab.mining.regions.new_finds import NewFindState
from strategy_lab.mining.regions.region_batch import RegionBatch

END_LIMIT = "limit"
END_NO_NEW_FIND = "no_new_find"
END_EVERY_COMBINATION = "every_combination_tested"
END_ONLY_REPEATS = "only_repeats"
END_STOPPED_BY_CALLER = "stopped_by_caller"


@dataclass(frozen=True, slots=True)
class GoodRegionChunk:
    __test__ = False

    genes: np.ndarray
    start: np.ndarray
    end: np.ndarray
    close: np.ndarray
    weekday_mask: np.ndarray
    trades: np.ndarray
    net: np.ndarray
    drawdown: np.ndarray
    fr: np.ndarray
    weekday_trades: np.ndarray
    weekday_net: np.ndarray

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
        for name in ("net", "drawdown", "fr"):
            array = np.asarray(getattr(self, name), dtype=np.float64)
            if array.ndim != 1 or array.shape[0] != size:
                raise ValueError(
                    f"{name} must be a one-dimensional array of length {size}"
                )
            object.__setattr__(self, name, array)
        weekday_trades = np.asarray(self.weekday_trades, dtype=np.int64)
        weekday_net = np.asarray(self.weekday_net, dtype=np.float64)
        if weekday_trades.ndim != 2 or weekday_trades.shape[0] != size:
            raise ValueError(
                f"weekday_trades must have {size} rows with one column per weekday"
            )
        if weekday_net.shape != weekday_trades.shape:
            raise ValueError("weekday_net must have the same shape as weekday_trades")
        object.__setattr__(self, "genes", genes)
        object.__setattr__(self, "weekday_trades", weekday_trades)
        object.__setattr__(self, "weekday_net", weekday_net)

    @property
    def size(self):
        return int(self.genes.shape[0])

    def as_batch(self):
        return RegionBatch(
            genes=self.genes,
            start=self.start,
            end=self.end,
            close=self.close,
            weekday_mask=self.weekday_mask,
            trades=self.trades,
            fr=self.fr,
        )


@dataclass(frozen=True, slots=True)
class BatchProgress:
    batch_number: int
    tests: int
    discarded_tests: int
    batch_tests: int
    batch_repeats: int
    batch_finds: int
    find_count: int
    tests_without_new: int
    last_find_test: int | None


@dataclass(frozen=True, slots=True)
class RoundResult:
    round_key: str
    end_reason: str
    tests: int
    discarded_tests: int
    best_score: float | None
    sharpe_count: int
    sharpe_mean: float | None
    sharpe_variance: float | None
    sharpe_best: float | None
    regions_evaluated: int
    tests_with_good_region: int
    good_region_count: int
    stored_region_count: int
    last_find_test: int | None
    find_count: int
    tests_without_new: int
    new_find_state: NewFindState
    occupied_cells: int
    total_cells: int
    batches: int
    elapsed_seconds: float
