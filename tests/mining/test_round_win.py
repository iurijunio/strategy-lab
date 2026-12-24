from datetime import date
import shutil

import numpy as np
import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import project_root
from strategy_lab.mining.search import search_round
from strategy_lab.mining.evaluation.evaluation import daily_sharpe, evaluate_test
from strategy_lab.mining.planning.plan import search_plan
from strategy_lab.mining.evaluation.prepared import prepare_round
from strategy_lab.mining.search.round_result import END_LIMIT, GoodRegionChunk
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from trading_core.candles.source import read_source
from trading_core.instruments.model import Instrument
from trading_core.strategies.channel_breakout import strategy

ROOT = project_root()
SOURCE = ROOT / "data" / "source" / "WIN_N"
ROUND_KEY = "M5:long:points:stop_multiple:opposite_signal"
WEEKDAY = {"mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5}
TESTS = 240


def minutes(text):
    hours, rest = text.split(":")
    return int(hours) * 60 + int(rest)


@pytest.fixture(scope="session")
def win_data(tmp_path_factory):
    config_root = tmp_path_factory.mktemp("win_config")
    shutil.copytree(ROOT / "configs" / "defaults", config_root / "configs" / "defaults")
    sheet = load_config(config_root, "instruments/win").model
    instrument = Instrument(
        **{name: getattr(sheet, name) for name in Instrument.model_fields}
    )
    search = load_config(config_root, "search").model
    plan = search_plan(config_root, "channel_breakout", "win")
    round_item = next(item for item in plan.rounds if item.key == ROUND_KEY)
    paths = sorted(SOURCE.glob("year=*/*.parquet"))
    candles = read_source(paths, instrument, end=date(2026, 6, 18))
    return {
        "sheet": sheet,
        "instrument": instrument,
        "search": search,
        "round": round_item,
        "candles": candles,
    }


def prepare(win_data):
    search = win_data["search"]
    sheet = win_data["sheet"]
    return prepare_round(
        win_data["candles"],
        strategy,
        win_data["round"],
        win_data["instrument"],
        weekdays=tuple(sorted(WEEKDAY[day] for day in sheet.trading_days)),
        last_entry_time=minutes(sheet.last_entry_time),
        forced_close_time=minutes(sheet.forced_close_time),
        time_step_minutes=search.time_step_minutes,
        min_weekdays=search.min_weekdays,
        good_region_min_trades=search.good_region_min_trades,
        signal_cache=SignalCache.from_megabytes(32),
    )


def search_for(win_data):
    return win_data["search"].model_copy(
        update={
            "max_tests_per_round": TESTS,
            "max_tests_without_new": 0,
            "batch_size": 120,
        }
    )


def flatten(chunks):
    if not chunks:
        return None
    names = (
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
    return GoodRegionChunk(
        **{
            name: np.concatenate([getattr(chunk, name) for chunk in chunks])
            for name in names
        }
    )


def direct_good(prepared, positions, result):
    if result.discarded or result.regions is None:
        return None, 0
    regions = result.regions
    min_trades = prepared.good_region_min_trades
    min_fr = 2.0
    mask = (
        regions.computed
        & np.isfinite(regions.fr)
        & (regions.fr >= min_fr)
        & (regions.trades >= min_trades)
    )
    pairs, groups = np.nonzero(mask)
    if pairs.size == 0:
        return None, 0
    best = result.best
    chosen = {}
    for index in range(pairs.size):
        group = int(groups[index])
        key = (
            -float(regions.fr[pairs[index], group]),
            -int(regions.trades[pairs[index], group]),
            int(regions.pair_end[pairs[index]]),
            int(regions.pair_close[pairs[index]]),
        )
        if group not in chosen or key < chosen[group][0]:
            chosen[group] = (key, index)
    keep = sorted(item[1] for item in chosen.values())
    pairs = pairs[keep]
    groups = groups[keep]
    grid = prepared.grids[best.start]
    genes = np.repeat(np.asarray([positions], dtype=np.int64), pairs.size, axis=0)
    return GoodRegionChunk(
        genes=genes,
        start=np.full(pairs.size, best.start, dtype=np.int64),
        end=regions.pair_end[pairs],
        close=regions.pair_close[pairs],
        weekday_mask=grid.group_masks[groups],
        trades=regions.trades[pairs, groups],
        net=regions.net[pairs, groups],
        drawdown=regions.drawdown[pairs, groups],
        fr=regions.fr[pairs, groups],
        weekday_trades=regions.weekday_trades[pairs],
        weekday_net=regions.weekday_net[pairs],
    ), int(mask.sum())


def flatten_rows(rows):
    if not rows:
        return None
    names = (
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
    return GoodRegionChunk(
        **{name: np.concatenate([getattr(row, name) for row in rows]) for name in names}
    )


def assert_same_chunk(left, right):
    assert (left is None) == (right is None)
    if left is None:
        return
    assert left.size == right.size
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
        a = getattr(left, name)
        b = getattr(right, name)
        if a.dtype.kind == "f":
            assert np.array_equal(a, b, equal_nan=True), name
        else:
            assert np.array_equal(a, b), name


def test_win_round_one_and_eight_threads_and_direct_evaluation(win_data, monkeypatch):
    search = search_for(win_data)
    calls = []
    original = search_round.evaluate_test

    def spy(prepared_arg, positions):
        calls.append(positions)
        return original(prepared_arg, positions)

    monkeypatch.setattr(search_round, "evaluate_test", spy)
    prepared_one = prepare(win_data)
    chunks_one = []
    result_one = search_round.run_round(
        prepared_one,
        search,
        cores=1,
        on_good_regions=chunks_one.append,
    )
    monkeypatch.setattr(search_round, "evaluate_test", original)
    prepared_many = prepare(win_data)
    chunks_many = []
    result_many = search_round.run_round(
        prepared_many,
        search,
        cores=8,
        on_good_regions=chunks_many.append,
    )
    assert result_one.end_reason == END_LIMIT
    assert result_one.tests == TESTS
    assert result_one.total_cells == 1296
    assert 0 < result_one.occupied_cells <= 1296
    assert len(calls) >= TESTS
    tested = calls[:TESTS]
    assert len(set(tested)) == TESTS
    assert result_one.good_region_count > 0
    for name in (
        "end_reason",
        "tests",
        "discarded_tests",
        "best_score",
        "sharpe_count",
        "sharpe_mean",
        "sharpe_variance",
        "sharpe_best",
        "regions_evaluated",
        "tests_with_good_region",
        "good_region_count",
        "stored_region_count",
        "last_find_test",
        "find_count",
        "tests_without_new",
        "occupied_cells",
        "total_cells",
        "batches",
    ):
        assert getattr(result_one, name) == getattr(result_many, name), name
    single = flatten(chunks_one)
    many = flatten(chunks_many)
    assert_same_chunk(single, many)

    direct_results = [evaluate_test(prepared_one, positions) for positions in tested]
    direct_sharpes = [
        value
        for result in direct_results
        if (value := daily_sharpe(prepared_one, result)) is not None
    ]
    assert result_one.tests == len(direct_results)
    assert result_one.discarded_tests == sum(
        1 for result in direct_results if result.discarded
    )
    assert result_one.best_score == max(result.score for result in direct_results)
    assert result_one.sharpe_count == len(direct_sharpes)
    assert result_one.regions_evaluated == sum(
        int(result.regions.computed.sum())
        for result in direct_results
        if result.regions is not None
    )
    expected_mean = sum(direct_sharpes) / len(direct_sharpes)
    expected_variance = sum(
        (value - expected_mean) ** 2 for value in direct_sharpes
    ) / len(direct_sharpes)
    assert result_one.sharpe_mean == pytest.approx(expected_mean, rel=1e-12)
    assert result_one.sharpe_variance == pytest.approx(expected_variance, rel=1e-12)
    assert result_one.sharpe_best == max(direct_sharpes)

    rows = []
    tests_with_good = 0
    total_good = 0
    for positions, result in zip(tested, direct_results):
        row, good_count = direct_good(prepared_one, positions, result)
        if row is not None:
            tests_with_good += 1
            rows.append(row)
        total_good += good_count
    direct = flatten_rows(rows)
    assert_same_chunk(single, direct)
    assert result_one.tests_with_good_region == tests_with_good
    assert result_one.good_region_count == total_good
    assert result_one.stored_region_count == direct.size
    assert result_one.stored_region_count == sum(row.size for row in rows)
