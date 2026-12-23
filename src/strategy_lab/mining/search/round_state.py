from strategy_lab.mining.evaluation.evaluation import daily_sharpe
from strategy_lab.mining.search.round_regions import (
    empty_batch,
    good_chunk_for_test,
    good_region_count_for_test,
    tracker_batch_for_test,
)
from strategy_lab.mining.search.round_result import (
    END_EVERY_COMBINATION,
    END_LIMIT,
    END_NO_NEW_FIND,
)


class RoundState:
    def __init__(self, prepared, search, layout, tracker):
        self.prepared = prepared
        self.search = search
        self.layout = layout
        self.tracker = tracker
        self.round_item = prepared.round_item
        self.gene_count = len(self.round_item.genes)
        self.min_trades = int(search.good_region_min_trades)
        self.min_fr = float(search.good_region_min_fr)
        self.seed_min_fr = float(search.seed_min_fr)
        self.max_tests = int(search.max_tests_per_round)
        self.max_without_new = int(search.max_tests_without_new)
        self.combinations = int(self.round_item.combinations)
        self.tests = 0
        self.discarded = 0
        self.best_score = None
        self.regions_evaluated = 0
        self.tests_with_good = 0
        self.good_count = 0
        self.stored_count = 0
        self.sharpe_count = 0
        self.sharpe_mean = 0.0
        self.sharpe_m2 = 0.0
        self.sharpe_best = None
        self.scores = {}
        self.cells = set()
        self.stop_reason = None
        self.batches = 0

    def add_sharpe(self, value):
        self.sharpe_count += 1
        delta = value - self.sharpe_mean
        self.sharpe_mean += delta / self.sharpe_count
        delta2 = value - self.sharpe_mean
        self.sharpe_m2 += delta * delta2
        if self.sharpe_best is None or value > self.sharpe_best:
            self.sharpe_best = value

    def add_test(self, positions, key, result, chunks):
        self.tests += 1
        self.cells.add(self.layout.measure(positions))
        if self.best_score is None or result.score > self.best_score:
            self.best_score = result.score
        self.scores[key] = result.score
        if result.discarded:
            self.discarded += 1
            return self.tracker.add_test(self.tests, empty_batch(self.gene_count))
        regions = result.regions
        if regions is not None:
            self.regions_evaluated += int(regions.computed.sum())
        good_count = good_region_count_for_test(result, self.min_trades, self.min_fr)
        self.good_count += good_count
        chunk = good_chunk_for_test(
            self.prepared, positions, result, self.min_trades, self.min_fr
        )
        if chunk is not None and chunk.size:
            self.tests_with_good += 1
            self.stored_count += chunk.size
            chunks.append(chunk)
        batch = tracker_batch_for_test(
            self.prepared,
            positions,
            result,
            self.min_trades,
            self.seed_min_fr,
            self.gene_count,
        )
        finds = self.tracker.add_test(self.tests, batch)
        sharpe = daily_sharpe(self.prepared, result)
        if sharpe is not None:
            self.add_sharpe(sharpe)
        return finds

    def stop_after_test(self):
        if self.max_without_new > 0 and self.tracker.stop_reached(self.max_without_new):
            return END_NO_NEW_FIND
        if self.tests >= self.combinations:
            return END_EVERY_COMBINATION
        if self.tests >= self.max_tests:
            return END_LIMIT
        return None

    def sharpe_snapshot(self):
        if not self.sharpe_count:
            return None, None, None
        return (
            self.sharpe_mean,
            self.sharpe_m2 / self.sharpe_count,
            self.sharpe_best,
        )
