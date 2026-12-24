import shutil

import numpy as np
from numba import njit

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import project_root
from strategy_lab.mining.evaluation.prepared import prepare_round
from strategy_lab.mining.planning.rounds import Gene, Round
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from strategy_lab.mining.files.round_files import (
    Column,
    FLOAT_SQL,
    INTEGER_SQL,
    gene_sql_type,
)
from trading_core.candles.model import Candles
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy
from trading_core.instruments.model import Instrument


@njit(nogil=True)
def probe_signal(open_, high, low, close, volume, tick, point, level):
    size = close.shape[0]
    long_ = np.zeros(size, dtype=np.bool_)
    short = np.zeros(size, dtype=np.bool_)
    for index in range(size):
        if close[index] == level:
            long_[index] = True
        elif close[index] == level + 100:
            short[index] = True
    return long_, short


def probe_strategy(python_signal=False):
    signal = (lambda *args: None) if python_signal else probe_signal
    return Strategy(
        name="round_probe",
        label="Round probe",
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
        signal=signal,
    )


def probe_instrument():
    return Instrument(
        source_folder="PROBE",
        source_symbol="PROBE",
        price_scale=1,
        tick_size=1,
        point_value=1.0,
        currency="BRL",
        timezone="UTC",
        clock_offset_minutes=0,
        brokerage=0.0,
        fees=0.0,
        slippage_ticks=0,
        holdout_months=1,
    )


def probe_candles():
    rows = []
    for offset in range(5):
        day = np.datetime64("2026-03-02", "D") + np.timedelta64(offset, "D")
        for minute in range(540, 611):
            close = 100 + ((minute - 540) % 7)
            open_ = 100 + ((minute - 541) % 7)
            rows.append(
                (
                    day,
                    minute,
                    open_,
                    max(open_, close) + 1,
                    min(open_, close) - 1,
                    close,
                )
            )
    stamps = np.array(
        [day + np.timedelta64(minute, "m") for day, minute, *_ in rows],
        dtype="datetime64[us]",
    )
    matrix = np.array([row[2:] for row in rows], dtype=np.int64)
    return Candles(
        ts=stamps,
        open=matrix[:, 0].copy(),
        high=matrix[:, 1].copy(),
        low=matrix[:, 2].copy(),
        close=matrix[:, 3].copy(),
        volume=np.ones(len(rows), dtype=np.int64),
    )


def probe_round():
    genes = (
        Gene("level", (100, 102, 104)),
        Gene("stop", (10000, 20000)),
        Gene("target", (2.0, 3.0)),
        Gene("window_start", ("09:00", "09:30")),
    )
    total = 1
    for gene in genes:
        total *= len(gene.values)
    return Round(
        timeframe="M1",
        direction="long",
        stop_type="points",
        target_type="stop_multiple",
        exit_mode="no_signal_exit",
        key="M1:long:points:stop_multiple:no_signal_exit",
        genes=genes,
        combinations=total,
    )


def make_prepared(python_signal=False, strategy=None, round_item=None, cache=None):
    return prepare_round(
        probe_candles(),
        probe_strategy(python_signal) if strategy is None else strategy,
        probe_round() if round_item is None else round_item,
        probe_instrument(),
        weekdays=(1, 2, 3, 4, 5),
        last_entry_time=600,
        forced_close_time=600,
        time_step_minutes=30,
        min_weekdays=1,
        good_region_min_trades=1,
        signal_cache=SignalCache(0) if cache is None else cache,
    )


def search_with(tmp_path, **changes):
    root = tmp_path / "project"
    shutil.copytree(
        project_root() / "configs" / "defaults",
        root / "configs" / "defaults",
        dirs_exist_ok=True,
    )
    model = load_config(root, "search").model
    changes.setdefault("good_region_min_trades", 1)
    return model.model_copy(update=changes)


def score_of(positions):
    return float(sum((index + 1) * value for index, value in enumerate(positions)))


def region_columns(round_item):
    columns = [
        Column("start", INTEGER_SQL),
        Column("end", INTEGER_SQL),
        Column("close", INTEGER_SQL),
        Column("weekday_mask", INTEGER_SQL),
        Column("trades", INTEGER_SQL),
        Column("net", FLOAT_SQL),
        Column("drawdown", FLOAT_SQL),
        Column("fr", FLOAT_SQL),
    ]
    for day in range(1, 8):
        columns.append(Column(f"weekday_trades_{day}", INTEGER_SQL))
    for day in range(1, 8):
        columns.append(Column(f"weekday_net_{day}", FLOAT_SQL))
    for gene in round_item.genes:
        columns.append(Column(f"gene_{gene.name}", gene_sql_type(gene)))
        columns.append(Column(f"position_{gene.name}", INTEGER_SQL))
    return tuple(columns)
