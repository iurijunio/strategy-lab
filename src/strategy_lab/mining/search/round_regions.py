import numpy as np

from strategy_lab.mining.regions.region_batch import RegionBatch
from strategy_lab.mining.search.round_result import GoodRegionChunk

CHUNK_FIELDS = (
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
)


def empty_batch(gene_count):
    return RegionBatch(
        genes=np.empty((0, gene_count), dtype=np.int64),
        start=np.empty(0, dtype=np.int64),
        end=np.empty(0, dtype=np.int64),
        close=np.empty(0, dtype=np.int64),
        weekday_mask=np.empty(0, dtype=np.int64),
        trades=np.empty(0, dtype=np.int64),
        fr=np.empty(0, dtype=np.float64),
    )


def _region_mask(regions, min_trades, min_fr):
    return (
        regions.computed
        & np.isfinite(regions.fr)
        & (regions.fr >= min_fr)
        & (regions.trades >= min_trades)
    )


def _rows_genes(positions, rows):
    return np.repeat(np.asarray([positions], dtype=np.int64), int(rows), axis=0)


def good_chunk_for_test(prepared, positions, result, min_trades, min_fr):
    if result.discarded or result.regions is None:
        return None
    regions = result.regions
    mask = _region_mask(regions, min_trades, min_fr)
    pairs, groups = np.nonzero(mask)
    if pairs.size == 0 or result.best is None:
        return None
    start = result.best.start
    grid = prepared.grids[start]
    return GoodRegionChunk(
        genes=_rows_genes(positions, pairs.size),
        start=np.full(pairs.size, start, dtype=np.int64),
        end=regions.pair_end[pairs],
        close=regions.pair_close[pairs],
        weekday_mask=grid.group_masks[groups],
        trades=regions.trades[pairs, groups],
        net=regions.net[pairs, groups],
        drawdown=regions.drawdown[pairs, groups],
        fr=regions.fr[pairs, groups],
        weekday_trades=regions.weekday_trades[pairs],
        weekday_net=regions.weekday_net[pairs],
    )


def tracker_batch_for_test(
    prepared, positions, result, min_trades, seed_min_fr, gene_count
):
    if result.discarded or result.regions is None:
        return empty_batch(gene_count)
    regions = result.regions
    mask = _region_mask(regions, min_trades, seed_min_fr)
    pairs, groups = np.nonzero(mask)
    if pairs.size == 0 or result.best is None:
        return empty_batch(gene_count)
    start = result.best.start
    grid = prepared.grids[start]
    return RegionBatch(
        genes=_rows_genes(positions, pairs.size),
        start=np.full(pairs.size, start, dtype=np.int64),
        end=regions.pair_end[pairs],
        close=regions.pair_close[pairs],
        weekday_mask=grid.group_masks[groups],
        trades=regions.trades[pairs, groups],
        fr=regions.fr[pairs, groups],
    )


def combine_chunks(chunks):
    if not chunks:
        return None
    if len(chunks) == 1:
        return chunks[0]
    return GoodRegionChunk(
        **{
            name: np.concatenate([getattr(chunk, name) for chunk in chunks])
            for name in CHUNK_FIELDS
        }
    )
