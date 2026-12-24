from dataclasses import FrozenInstanceError
from math import prod, sqrt

import numpy as np
import pytest
from numba import njit

from strategy_lab.mining.evaluation import evaluation
from strategy_lab.mining.evaluation.evaluation import (
    BestRegion,
    TestResult,
    daily_sharpe,
    evaluate_test,
)
from strategy_lab.mining.evaluation.prepared import PreparedRound, prepare_round
from strategy_lab.mining.planning.rounds import Gene, Round
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from trading_core.candles.model import Candles
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy
from trading_core.instruments.model import Instrument


@njit(nogil=True)
def eval_signal(open_, high, low, close, volume, tick, point, level):
    size = close.shape[0]
    long_ = np.zeros(size, dtype=np.bool_)
    short = np.zeros(size, dtype=np.bool_)
    for index in range(size):
        if close[index] == level:
            long_[index] = True
        elif close[index] == level + 100:
            short[index] = True
    return long_, short


def make_strategy():
    return Strategy(
        name="eval_probe",
        label="Eval probe",
        params=(
            ParamSpec(
                name="level",
                label="Level",
                kind="signal",
                type="int",
                min=0,
                max=None,
                default=100,
                step=1,
                step_mode="fixed",
            ),
        ),
        warmup=lambda values: 0,
        signal=eval_signal,
    )


def make_instrument(**overrides):
    values = {
        "source_folder": "PROBE",
        "source_symbol": "PROBE",
        "price_scale": 1,
        "tick_size": 1,
        "point_value": 1.0,
        "currency": "BRL",
        "timezone": "UTC",
        "clock_offset_minutes": 0,
        "brokerage": 0.0,
        "fees": 0.0,
        "slippage_ticks": 0,
        "holdout_months": 1,
    }
    values.update(overrides)
    return Instrument(**values)


def make_candles(rows):
    stamps = [
        np.datetime64(day, "D") + np.timedelta64(minute, "m")
        for day, minute, *_ in rows
    ]
    matrix = np.array([row[2:] for row in rows], dtype=np.int64)
    return Candles(
        ts=np.array(stamps, dtype="datetime64[us]"),
        open=matrix[:, 0].copy(),
        high=matrix[:, 1].copy(),
        low=matrix[:, 2].copy(),
        close=matrix[:, 3].copy(),
        volume=np.ones(len(rows), dtype=np.int64),
    )


def make_round(
    *,
    direction="long",
    exit_mode="no_signal_exit",
    stop_type="points",
    target_type="stop_multiple",
    levels=(100,),
    stops=(10000,),
    targets=(6.0,),
    starts=("09:00",),
):
    genes = (
        Gene("level", tuple(levels)),
        Gene("stop", tuple(stops)),
        Gene("target", tuple(targets)),
        Gene("window_start", tuple(starts)),
    )
    return Round(
        timeframe="M1",
        direction=direction,
        stop_type=stop_type,
        target_type=target_type,
        exit_mode=exit_mode,
        key="M1:long:points:stop_multiple:no_signal_exit",
        genes=genes,
        combinations=prod(len(gene.values) for gene in genes),
    )


def build(
    candles,
    round_item,
    *,
    weekdays=(1, 2, 3, 4, 5),
    last_entry_time=550,
    forced_close_time=560,
    time_step_minutes=10,
    min_weekdays=1,
    min_trades=1,
    instrument=None,
    cache=None,
):
    return prepare_round(
        candles,
        make_strategy(),
        round_item,
        make_instrument() if instrument is None else instrument,
        weekdays=weekdays,
        last_entry_time=last_entry_time,
        forced_close_time=forced_close_time,
        time_step_minutes=time_step_minutes,
        min_weekdays=min_weekdays,
        good_region_min_trades=min_trades,
        signal_cache=cache,
    )


def test_prepare_round_arrays_resample_and_shared_grids():
    candles = make_candles(
        [
            ("2026-03-02", 540, 100, 101, 99, 100),
            ("2026-03-02", 541, 101, 102, 100, 101),
            ("2026-03-02", 600, 100, 101, 99, 100),
            ("2026-03-03", 540, 100, 101, 99, 100),
            ("2026-03-03", 541, 100, 101, 99, 100),
        ]
    )
    round_item = make_round(starts=("09:00", "09:30"))
    cache = SignalCache(0)
    prepared = build(
        candles,
        round_item,
        weekdays=(1, 2),
        last_entry_time=600,
        forced_close_time=630,
        time_step_minutes=30,
        min_weekdays=1,
        cache=cache,
    )
    assert isinstance(prepared, PreparedRound)
    assert prepared.open.dtype == np.int64
    assert prepared.volume.dtype == np.int64
    expected_days = candles.ts.astype("datetime64[D]").astype(np.int64)
    assert np.array_equal(prepared.days, expected_days)
    expected_minutes = candles.ts.astype("datetime64[m]").astype(np.int64) % 1440
    assert np.array_equal(prepared.minutes, expected_minutes)
    assert np.array_equal(
        prepared.resampled.last, np.arange(len(candles), dtype=np.int64)
    )
    assert prepared.resampled.timeframe == 1
    assert prepared.resampled.count == len(candles)
    assert np.array_equal(prepared.resampled.open, candles.open)
    assert prepared.window_starts == (540, 570)
    assert sorted(prepared.grids) == [540, 570]
    first = prepared.grids[540]
    second = prepared.grids[570]
    for name in (
        "ts",
        "minute",
        "weekday",
        "day_of_bar",
        "close",
        "day_ids",
        "groups",
        "group_masks",
        "weekday_slot",
        "slot_offsets",
        "slot_groups",
    ):
        assert getattr(first, name) is getattr(second, name)
    assert first.close_bars is not second.close_bars
    assert np.array_equal(prepared.sessions, np.unique(expected_days))
    assert prepared.signal_cache is cache


def test_early_discard_bound_score_and_engine_not_run(monkeypatch):
    candles = make_candles(
        [
            ("2026-03-02", 540, 100, 101, 99, 100),
            ("2026-03-02", 541, 101, 102, 100, 101),
            ("2026-03-02", 542, 200, 201, 199, 200),
            ("2026-03-02", 543, 100, 101, 99, 100),
            ("2026-03-03", 540, 100, 101, 99, 100),
            ("2026-03-03", 541, 101, 102, 100, 101),
        ]
    )
    round_item = make_round(starts=("09:00", "09:01"))
    cases = [
        (0, (1,), "long", 1),
        (0, (1,), "short", 1),
        (0, (1,), "both", 2),
        (0, (1, 2), "long", 2),
        (0, (1, 2), "short", 1),
        (0, (1, 2), "both", 3),
        (1, (1,), "long", 0),
        (1, (1,), "short", 1),
        (1, (1, 2), "long", 0),
        (1, (1, 2), "short", 1),
        (1, (1, 2), "both", 1),
    ]

    def boom(*args, **kwargs):
        raise AssertionError("engine ran for a discarded test")

    monkeypatch.setattr(evaluation, "build_plan", boom)
    monkeypatch.setattr(evaluation, "execute_fast", boom)
    for start_index, weekdays, direction, expected in cases:
        current = make_round(
            direction=direction,
            starts=("09:00", "09:01"),
        )
        prepared = build(
            candles,
            current,
            weekdays=weekdays,
            last_entry_time=543,
            forced_close_time=545,
            time_step_minutes=1,
            min_trades=100,
        )
        result = evaluate_test(prepared, (0, 0, 0, start_index))
        assert isinstance(result, TestResult)
        assert result.discarded is True
        assert result.bound == expected
        assert result.score == -1e9 + expected
        assert result.regions is None
        assert result.trades is None
        assert result.best is None
        assert daily_sharpe(prepared, result) is None
    with pytest.raises(FrozenInstanceError):
        result.score = 0.0


def test_score_best_region_tie_and_regions_min_trades():
    candles = make_candles(
        [
            ("2026-03-02", 540, 100, 101, 99, 100),
            ("2026-03-02", 541, 100, 101, 99, 101),
            ("2026-03-02", 542, 102, 103, 101, 102),
            ("2026-03-03", 540, 100, 101, 99, 100),
            ("2026-03-03", 541, 100, 101, 99, 101),
            ("2026-03-03", 542, 99, 100, 98, 99),
        ]
    )
    prepared = build(
        candles,
        make_round(),
        weekdays=(1, 2),
        last_entry_time=550,
        forced_close_time=560,
        time_step_minutes=10,
        min_weekdays=1,
        min_trades=1,
        instrument=make_instrument(brokerage=0.0, fees=0.0, slippage_ticks=0),
    )
    result = evaluate_test(prepared, (0, 0, 0, 0))
    assert result.discarded is False
    assert result.bound == 2
    regions = result.regions
    assert regions is not None
    assert result.trades is not None
    assert bool(np.all(regions.computed))
    computed = regions.computed
    expected_fr = float(regions.fr[computed].max())
    assert result.score == expected_fr
    assert result.score == 2.0
    best = result.best
    assert isinstance(best, BestRegion)
    assert (best.start, best.end, best.close) == (540, 550, 550)
    assert best.weekdays == (1,)
    assert best.trades == 1
    assert best.net == 2.0
    assert best.drawdown == 1.0
    assert best.fr == 2.0
    assert best.pair == 0
    assert best.group == 0
    assert result.trades.entry_i.tolist() == [1, 4]
    assert result.trades.exit_i.tolist() == [2, 5]


def test_no_acceptable_region_fallback_and_min_trades_skips_drawdown():
    candles = make_candles(
        [
            ("2026-03-02", 540, 100, 101, 99, 100),
            ("2026-03-02", 541, 100, 101, 99, 100),
            ("2026-03-02", 542, 100, 101, 99, 100),
            ("2026-03-02", 543, 101, 102, 100, 101),
            ("2026-03-02", 544, 101, 102, 100, 101),
        ]
    )
    prepared = build(
        candles,
        make_round(),
        weekdays=(1,),
        last_entry_time=543,
        forced_close_time=544,
        time_step_minutes=1,
        min_weekdays=1,
        min_trades=3,
    )
    result = evaluate_test(prepared, (0, 0, 0, 0))
    assert result.discarded is False
    assert result.bound == 3
    regions = result.regions
    assert regions is not None
    assert int(regions.trades.max()) == 1
    assert not bool(np.any(regions.computed))
    assert bool(np.all(np.isnan(regions.fr)))
    assert bool(np.all(np.isnan(regions.drawdown)))
    assert result.score == -1e9 + 1
    assert result.best is None
    assert daily_sharpe(prepared, result) is None


def test_daily_sharpe_by_hand_counts_zero_trade_sessions():
    rows = []
    for day, exit_price in (
        ("2026-03-02", 101),
        ("2026-03-03", 102),
        ("2026-03-04", 103),
        ("2026-03-05", 104),
    ):
        rows.extend(
            [
                (day, 540, 100, 101, 99, 100),
                (day, 541, 100, 101, 99, 100),
                (day, 542, exit_price, exit_price + 1, exit_price - 1, exit_price),
            ]
        )
    rows.extend(
        [
            ("2026-03-06", 540, 101, 102, 100, 101),
            ("2026-03-06", 541, 101, 102, 100, 101),
            ("2026-03-06", 542, 101, 102, 100, 101),
        ]
    )
    candles = make_candles(rows)
    prepared = build(
        candles,
        make_round(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=550,
        forced_close_time=560,
        time_step_minutes=10,
        min_weekdays=5,
        min_trades=1,
    )
    result = evaluate_test(prepared, (0, 0, 0, 0))
    assert result.best is not None
    assert result.best.weekdays == (1, 2, 3, 4, 5)
    assert len(prepared.sessions) == 5
    values = np.array([1.0, 2.0, 3.0, 4.0, 0.0])
    expected = float(np.mean(values)) / float(np.std(values, ddof=1)) * sqrt(252.0)
    assert daily_sharpe(prepared, result) == pytest.approx(expected, rel=1e-12)


def test_fractional_stop_is_not_truncated():
    candles = make_candles(
        [
            ("2026-03-02", 540, 10000, 10000, 10000, 10000),
            ("2026-03-02", 541, 10000, 10000, 9900, 9950),
            ("2026-03-02", 542, 9950, 9950, 9875, 9900),
        ]
    )
    prepared = build(
        candles,
        make_round(levels=(10000,), stops=(1.25,)),
        weekdays=(1,),
        instrument=make_instrument(price_scale=100, tick_size=0.25),
    )
    trades = evaluate_test(prepared, (0, 0, 0, 0)).trades
    assert trades.exit_i.tolist() == [2]
    assert trades.exit_px.tolist() == [9875]


def test_prepared_candles_given_to_strategies_are_read_only():
    candles = make_candles([("2026-03-02", 540, 100, 101, 99, 100)])
    resampled = build(candles, make_round(), weekdays=(1,)).resampled
    for name in ("open", "high", "low", "close", "volume", "last"):
        assert not getattr(resampled, name).flags.writeable
    assert not candles.close.flags.writeable


@pytest.mark.parametrize("point_value", [1.0, 0.7])
def test_daily_sharpe_equal_days_return_zero(point_value):
    rows = []
    for day in ("2026-03-02", "2026-03-03", "2026-03-04"):
        rows.extend(
            [
                (day, 540, 100, 101, 99, 100),
                (day, 541, 100, 101, 99, 100),
                (day, 542, 101, 102, 100, 101),
            ]
        )
    candles = make_candles(rows)
    prepared = build(
        candles,
        make_round(),
        weekdays=(1, 2, 3),
        min_weekdays=3,
        instrument=make_instrument(point_value=point_value),
    )
    result = evaluate_test(prepared, (0, 0, 0, 0))
    assert result.best is not None
    assert daily_sharpe(prepared, result) == 0.0
