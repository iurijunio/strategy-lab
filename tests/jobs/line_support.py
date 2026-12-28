import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb
import numpy as np
from numba import njit

import strategy_lab.strategies as strategy_registry
from strategy_lab.config.load import load_config
from strategy_lab.config.models import InstrumentSheet, SearchConfig, StrategyConfig
from strategy_lab.config.paths import project_root
from strategy_lab.jobs.prepare.configuration import configuration_snapshot, job_plan
from strategy_lab.jobs.prepare.signature import code_signature
from strategy_lab.mining.evaluation.signal_cache import compute_compact_signals
from strategy_lab.mining.files.result_folder import result_folder_path
from strategy_lab.mining.files.round_writer import RoundWriter
from strategy_lab.mining.regions.near_copies import build_lines
from strategy_lab.mining.search.round_result import GoodRegionChunk
from strategy_lab.storage.candles.catalog import CatalogEntry, replace_months
from strategy_lab.storage.candles.pins import pin_task_candles
from strategy_lab.storage.candles.reader import CANDLE_FORMAT_VERSION
from strategy_lab.storage.queue.rounds import (
    record_round_result,
    start_round,
)
from strategy_lab.storage.queue.tasks import create_task, update_task
from trading_core.candles.model import Candles
from trading_core.candles.signature import signature
from trading_core.candles.stored import write_stored
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy
from trading_core.instruments.clock import local_day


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


def probe_strategy(name="channel_breakout"):
    return Strategy(
        name=name,
        label="Line probe",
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
        signal=probe_signal,
    )


def install_probe(monkeypatch, strategy=None):
    probe = probe_strategy() if strategy is None else strategy
    monkeypatch.setattr(strategy_registry, "get_strategy", lambda name: probe)
    monkeypatch.setattr(strategy_registry, "get_declaration", lambda name: probe)


def micros(stamp):
    return int(np.datetime64(stamp, "us").astype("int64"))


def make_candle_day(day, rows, month="2025-01"):
    ts = []
    data = []
    for minute, open_, high, low, close in rows:
        hours, rest = divmod(minute, 60)
        text = f"{day}T{hours:02d}:{rest:02d}:00"
        ts.append(np.datetime64(text, "us"))
        data.append((open_, high, low, close))
    matrix = np.asarray(data, dtype=np.int64)
    return Candles(
        ts=np.asarray(ts, dtype="datetime64[us]"),
        open=matrix[:, 0].copy(),
        high=matrix[:, 1].copy(),
        low=matrix[:, 2].copy(),
        close=matrix[:, 3].copy(),
        volume=np.ones(len(rows), dtype=np.int64),
    )


def store_months(data_path, instrument, sheet, months):
    entries = []
    for month, candles in months:
        relative = f"candles/{instrument}/{month}/v1.parquet"
        target = Path(data_path) / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        write_stored(target, candles)
        entries.append(
            CatalogEntry(
                instrument=instrument,
                month=month,
                version=1,
                relative_path=relative,
                candle_format_version=CANDLE_FORMAT_VERSION,
                signature=signature(candles),
                candle_count=len(candles),
                first_ts=micros(candles.ts[0]),
                last_ts=micros(candles.ts[-1]),
                price_scale=sheet["price_scale"],
                timezone=sheet["timezone"],
                clock_offset_minutes=sheet["clock_offset_minutes"],
                origin="source",
                imported_at="2025-03-01T00:00:00+00:00",
            )
        )
    replace_months(Path(data_path), instrument, entries)


def sheet_dict(**overrides):
    values = {
        "source_folder": "ALPHA_P",
        "source_symbol": "ALPHA$P",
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
        "timeframes": ["M1"],
        "trading_days": ["mon"],
        "first_entry_time": "09:00",
        "last_entry_time": "09:30",
        "forced_close_time": "09:30",
        "stop_points": {"default": {"from": 2, "to": 2, "step": 1}},
    }
    values.update(overrides)
    return values


def search_dict(**overrides):
    values = {
        "directions": ["long"],
        "stop_types": ["points"],
        "stop_percent": {"from": 2.0, "to": 2.0, "step": 1.0},
        "target_types": ["stop_multiple"],
        "target_multiple": {"from": 1.0, "to": 1.0, "step": 1.0},
        "time_step_minutes": 30,
        "min_weekdays": 1,
        "max_tests_per_round": 10,
        "max_tests_without_new": 0,
        "batch_size": 10,
        "stop_bins": 1,
        "target_bins": 1,
        "parameter_bins": 1,
        "max_split_parameters": 3,
        "good_region_min_trades": 1,
        "good_region_min_fr": 0.0001,
        "near_copy_max_steps": 2,
        "good_marker_min_members": 3,
        "seed_min_fr": 0.0001,
    }
    values.update(overrides)
    return values


def strategy_dict(**overrides):
    values = {
        "exit_modes": ["no_signal_exit"],
        "instruments": {
            "alpha": {
                "level": {
                    "default": {
                        "from": 100,
                        "to": 100,
                        "step": 1,
                        "test_zero": False,
                    }
                }
            }
        },
    }
    values.update(overrides)
    return values


def make_snapshot(strategy_data, search_data, sheet_data):
    return configuration_snapshot(
        StrategyConfig.model_validate(strategy_data),
        SearchConfig.model_validate(search_data),
        InstrumentSheet.model_validate(sheet_data),
    )


def write_line_round(
    folder,
    round_item,
    weekdays,
    rows,
    lines_settings,
):
    chunks = []
    for row in rows:
        genes = row.get("genes", tuple(0 for _ in round_item.genes))
        chunk = GoodRegionChunk(
            genes=np.asarray([genes], dtype=np.int64),
            start=np.asarray([row["start"]], dtype=np.int64),
            end=np.asarray([row["end"]], dtype=np.int64),
            close=np.asarray([row["close"]], dtype=np.int64),
            weekday_mask=np.asarray([row["weekday_mask"]], dtype=np.int64),
            trades=np.asarray([row["trades"]], dtype=np.int64),
            net=np.asarray([row["net"]], dtype=np.float64),
            drawdown=np.asarray([row["drawdown"]], dtype=np.float64),
            fr=np.asarray([row["fr"]], dtype=np.float64),
            weekday_trades=np.asarray(row["weekday_trades"], dtype=np.int64).reshape(
                1, len(weekdays)
            ),
            weekday_net=np.asarray(row["weekday_net"], dtype=np.float64).reshape(
                1, len(weekdays)
            ),
        )
        chunks.append(chunk)
    writer = RoundWriter(folder, round_item, weekdays)
    for chunk in chunks:
        writer.on_good_regions(chunk)
    batch = writer.collect_batch()
    lines = build_lines(batch, **lines_settings)
    writer.commit(lines)
    return lines


def make_task_project(
    tmp_path,
    monkeypatch,
    months,
    *,
    strategy_data=None,
    search_data=None,
    sheet_data=None,
    strategy=None,
    name="project",
):
    install_probe(monkeypatch, strategy)
    root = tmp_path / name
    defaults = root / "configs" / "defaults"
    defaults.mkdir(parents=True)
    device = {
        "max_parallel_jobs": 1,
        "max_memory_mb": 1024,
        "data_path": "data",
        "cores": 1,
        "signal_cache_mb": 8,
    }
    (defaults / "device.json").write_text(json.dumps(device), encoding="utf-8")
    data_path = root / "data"
    data_path.mkdir()
    sheet_values = sheet_dict() if sheet_data is None else sheet_dict(**sheet_data)
    search_values = search_dict() if search_data is None else search_dict(**search_data)
    strategy_values = (
        strategy_dict() if strategy_data is None else strategy_dict(**strategy_data)
    )
    snapshot = make_snapshot(strategy_values, search_values, sheet_values)
    store_months(data_path, "alpha", sheet_values, months)
    task = create_task(
        data_path,
        "search",
        "channel_breakout",
        "alpha",
        configuration=snapshot,
        code_signature=code_signature(),
    )
    pinned = pin_task_candles(data_path, task.id, sheet_values["holdout_months"])
    sheet_model = InstrumentSheet.model_validate(sheet_values)
    day = local_day(datetime.now(timezone.utc), sheet_model).isoformat()
    result_folder = result_folder_path("alpha", "channel_breakout", task.id, day)
    updated = update_task(
        data_path,
        task.id,
        total_rounds=1,
        result_folder=result_folder,
    )
    task = updated
    folder = data_path / result_folder
    folder.mkdir(parents=True, exist_ok=True)
    job = job_plan(task.configuration, task.strategy, task.instrument)
    round_item = job.plan.rounds[0]
    return root, data_path, task, folder, round_item, job


def start_done_round(data_path, task, round_item):
    start_round(data_path, task.id, 1, round_item.key)
    summary = {
        "round_key": round_item.key,
        "end_reason": "limit",
        "tests": 1,
        "discarded_tests": 0,
        "tests_with_good_region": 1,
        "good_region_count": 1,
        "stored_region_count": 1,
        "lines": 1,
        "lines_to_scan": 1,
        "elapsed_seconds": 0.0,
        "last_find_test": None,
        "find_count": 0,
        "regions_evaluated": 1,
        "tests_without_acceptable_region": 0,
        "sharpe_count": 0,
        "sharpe_mean": None,
        "sharpe_variance": None,
        "sharpe_best": None,
    }
    record_round_result(
        data_path,
        task.id,
        1,
        summary,
        attempt_date="2025-01-10",
    )


def line_settings_for(job):
    return {
        "near_copy_max_steps": job.search.near_copy_max_steps,
        "good_region_min_trades": job.search.good_region_min_trades,
        "good_region_min_fr": job.search.good_region_min_fr,
        "good_marker_min_members": job.search.good_marker_min_members,
        "seed_min_fr": job.search.seed_min_fr,
    }


def make_single_line(
    tmp_path,
    monkeypatch,
    months,
    row,
    *,
    strategy_data=None,
    search_data=None,
    sheet_data=None,
):
    root, data_path, task, folder, round_item, job = make_task_project(
        tmp_path,
        monkeypatch,
        months,
        strategy_data=strategy_data,
        search_data=search_data,
        sheet_data=sheet_data,
    )
    start_done_round(data_path, task, round_item)
    lines = write_line_round(
        folder,
        round_item,
        (1,),
        [row],
        line_settings_for(job),
    )
    assert len(lines) == 1
    return root, data_path, task, folder, round_item, job


def rewrite_metadata(path, updates):
    path = Path(path)
    with duckdb.connect(":memory:") as connection:
        rows = connection.execute(
            "SELECT key, value FROM parquet_kv_metadata(?)", [str(path)]
        ).fetchall()
        metadata = {}
        for key, value in rows:
            text_key = key.decode("utf-8") if isinstance(key, bytes) else str(key)
            text_value = (
                value.decode("utf-8") if isinstance(value, bytes) else str(value)
            )
            metadata[text_key] = text_value
        metadata.update(updates)
        parts = []
        for key, value in metadata.items():
            escaped = str(value).replace("'", "''")
            parts.append(f"{key}: '{escaped}'")
        temp = path.with_name(path.name + ".meta")
        connection.execute(
            f"COPY (SELECT * FROM read_parquet(?)) TO ? (FORMAT PARQUET, "
            f"COMPRESSION ZSTD, KV_METADATA {{{', '.join(parts)}}})",
            [str(path), str(temp)],
        )
    os.replace(temp, path)


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def hand_day_rows_long():
    rows = [
        (540, 100, 100, 100, 100),
        (541, 100, 100, 100, 100),
        (542, 100, 103, 99, 101),
        (543, 101, 101, 100, 100),
        (544, 100, 101, 97, 98),
        (545, 98, 98, 98, 100),
        (546, 100, 101, 99, 100),
    ]
    for minute in range(547, 570):
        rows.append((minute, 100, 101, 99, 100))
    rows.append((570, 100, 101, 100, 101))
    return rows


def hand_month(day="2025-01-06"):
    return make_candle_day(day, hand_day_rows_long())


def stored_row(**overrides):
    values = {
        "start": 540,
        "end": 570,
        "close": 570,
        "weekday_mask": 1,
        "trades": 1,
        "net": 1.0,
        "drawdown": 1.0,
        "fr": 1.0,
        "weekday_trades": [1],
        "weekday_net": [1.0],
    }
    values.update(overrides)
    return values


def feb_candle():
    return make_candle_day("2025-02-10", [(540, 100, 100, 100, 100)])


def make_task_project_for_hand(tmp_path, monkeypatch):
    feb = make_candle_day("2025-02-10", [(540, 100, 100, 100, 100)])
    root, data_path, task, folder, round_item, job = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb)],
    )
    start_done_round(data_path, task, round_item)
    write_line_round(
        folder,
        round_item,
        (1,),
        [
            stored_row(
                trades=3,
                net=1.0,
                drawdown=2.0,
                fr=0.5,
                weekday_trades=[3],
            )
        ],
        line_settings_for(job),
    )
    return root, data_path, task, folder, round_item, job
