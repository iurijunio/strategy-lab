from strategy_lab.mining.regions.near_copies import build_lines
from strategy_lab.mining.search.round_result import END_STOPPED_BY_CALLER
from strategy_lab.mining.files.round_summary import build_summary
from strategy_lab.mining.files.round_writer import RoundWriter
from strategy_lab.mining.search.search_round import run_round


def run_and_store_round(
    folder,
    prepared,
    search,
    *,
    cores=1,
    main_parameters=(),
    on_batch=None,
    pool=None,
    before_commit=None,
):
    writer = RoundWriter(folder, prepared.round_item, prepared.weekdays)
    try:
        result = run_round(
            prepared,
            search,
            cores=cores,
            main_parameters=main_parameters,
            on_batch=on_batch,
            on_good_regions=writer.on_good_regions,
            pool=pool,
        )
        if result.end_reason == END_STOPPED_BY_CALLER:
            writer.abort()
            return build_summary(result, ())
        if before_commit is not None and not before_commit(result):
            writer.abort()
            return None
        prepared.signal_cache.clear()
        batch = writer.collect_batch()
        lines = build_lines(
            batch,
            near_copy_max_steps=int(search.near_copy_max_steps),
            good_region_min_trades=int(search.good_region_min_trades),
            good_region_min_fr=float(search.good_region_min_fr),
            good_marker_min_members=int(search.good_marker_min_members),
            seed_min_fr=float(search.seed_min_fr),
        )
        del batch
        writer.commit(lines)
        return build_summary(result, lines)
    except BaseException:
        writer.abort()
        raise
    finally:
        prepared.signal_cache.clear()
