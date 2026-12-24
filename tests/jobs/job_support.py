import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from strategy_lab.jobs.prepare.import_guard import write_import_day
from strategy_lab.mining.files.result_folder import result_folder_path
from strategy_lab.storage.candles.catalog import CatalogEntry, replace_months
from strategy_lab.storage.candles.reader import CANDLE_FORMAT_VERSION
from strategy_lab.storage.queue.tasks import create_task
from trading_core.candles.model import Candles
from trading_core.candles.signature import signature
from trading_core.candles.stored import write_stored
from trading_core.instruments.clock import local_day
from trading_core.instruments.model import Instrument

INSTRUMENT = "alpha"
STRATEGY_NAME = "channel_breakout"
FACTORY_DEVICE = {
    "max_parallel_jobs": 1,
    "max_memory_mb": 1024,
    "data_path": "data",
    "cores": 1,
    "signal_cache_mb": 128,
}
DEVICE = {
    "max_parallel_jobs": 1,
    "max_memory_mb": 4096,
    "data_path": "data",
    "cores": 1,
    "signal_cache_mb": 8,
}
AUTO = {
    "cores_fraction": "2/3",
    "memory_fraction": "1/4",
    "min_cores": 1,
    "min_memory_mb": 1024,
}
SEARCH = {
    "directions": ["long"],
    "stop_types": ["points"],
    "stop_percent": {"from": 0.1, "to": 1.0, "step": "25%"},
    "target_types": ["stop_multiple"],
    "target_multiple": {"from": 2.0, "to": 2.0, "step": 1.0},
    "time_step_minutes": 30,
    "min_weekdays": 1,
    "max_tests_per_round": 50,
    "max_tests_without_new": 0,
    "batch_size": 2,
    "stop_bins": 1,
    "target_bins": 1,
    "parameter_bins": 1,
    "max_split_parameters": 3,
    "good_region_min_trades": 1,
    "good_region_min_fr": 0.0001,
    "near_copy_max_steps": 2,
    "good_marker_min_members": 3,
    "seed_min_fr": 5.0,
}
STRATEGY = {
    "exit_modes": ["no_signal_exit"],
    "instruments": {
        INSTRUMENT: {
            "channel_period": {
                "default": {
                    "from": 2,
                    "to": 2,
                    "step": 1,
                    "test_zero": False,
                }
            },
            "offset_ticks": {
                "default": {
                    "from": 0,
                    "to": 0,
                    "step": 1,
                    "test_zero": False,
                }
            },
            "min_width_points": {
                "default": {
                    "from": 0,
                    "to": 0,
                    "step": 1,
                    "test_zero": False,
                }
            },
        }
    },
}
SHEET = {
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
    "trading_days": ["mon", "tue", "wed", "thu", "fri"],
    "first_entry_time": "09:00",
    "last_entry_time": "10:30",
    "forced_close_time": "10:30",
    "stop_points": {"default": {"from": 100, "to": 200, "step": 100}},
}


@dataclass(frozen=True)
class JobProject:
    root: Path
    data_path: Path
    sheet: dict


def write_json(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def build_months() -> list[tuple[str, Candles]]:
    january = []
    day = np.datetime64("2025-01-02", "D")
    end = np.datetime64("2025-01-27", "D")
    minute = np.arange(0, 191, dtype=np.int64)
    times = (minute + 540) * np.timedelta64(1, "m")
    while day <= end:
        if day.astype("datetime64[D]").astype(int) % 7 not in (5, 6):
            january.append(day + times)
        day = day + np.timedelta64(1, "D")
    stamps = np.concatenate(january).astype("datetime64[us]")
    index = np.arange(stamps.shape[0], dtype=np.int64)
    phase = index % 160
    base = np.where((index // 160) % 2 == 0, phase, 160 - phase)
    close = 10000 + base * 3
    open_ = np.concatenate(([close[0]], close[:-1]))
    high = np.maximum(open_, close) + 2
    low = np.minimum(open_, close) - 2
    volume = np.ones(stamps.shape[0], dtype=np.int64)
    jan = Candles(
        ts=stamps,
        open=open_.astype(np.int64),
        high=high.astype(np.int64),
        low=low.astype(np.int64),
        close=close.astype(np.int64),
        volume=volume,
    )
    feb_ts = np.array(["2025-02-28T09:00:00"], dtype="datetime64[us]")
    feb = Candles(
        ts=feb_ts,
        open=np.array([10100], dtype=np.int64),
        high=np.array([10102], dtype=np.int64),
        low=np.array([10098], dtype=np.int64),
        close=np.array([10100], dtype=np.int64),
        volume=np.array([1], dtype=np.int64),
    )
    return [("2025-01", jan), ("2025-02", feb)]


def _micros(value) -> int:
    return int(np.datetime64(value, "us").astype("int64"))


def store_candles(data_path: Path, sheet: dict, instrument: str = INSTRUMENT):
    entries = []
    for month, candles in build_months():
        relative = f"candles/{instrument}/{month}/v1.parquet"
        target = data_path / relative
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
                first_ts=_micros(candles.ts[0]),
                last_ts=_micros(candles.ts[-1]),
                price_scale=sheet["price_scale"],
                timezone=sheet["timezone"],
                clock_offset_minutes=sheet["clock_offset_minutes"],
                origin="source",
                imported_at="2025-03-01T00:00:00+00:00",
            )
        )
    replace_months(data_path, instrument, entries)


def instrument_model(sheet: dict) -> Instrument:
    values = {name: sheet[name] for name in Instrument.model_fields}
    return Instrument(**values)


def make_project(
    tmp_path: Path,
    *,
    search=None,
    strategy=None,
    sheet=None,
    device=None,
    candles=True,
    marker=True,
    name="project",
) -> JobProject:
    root = tmp_path / name
    defaults = root / "configs" / "defaults"
    search_data = {**SEARCH, **(search or {})}
    strategy_data = {**STRATEGY, **(strategy or {})}
    sheet_data = {**SHEET, **(sheet or {})}
    device_data = {**DEVICE, **(device or {})}
    write_json(defaults / "device.json", FACTORY_DEVICE)
    write_json(defaults / "device_auto.json", AUTO)
    write_json(defaults / "search.json", search_data)
    write_json(defaults / "import.json", {"source_path": "data/source"})
    write_json(defaults / "instruments" / f"{INSTRUMENT}.json", sheet_data)
    write_json(
        defaults / "strategies" / f"{STRATEGY_NAME}.json",
        strategy_data,
    )
    write_json(root / "configs" / "device.json", device_data)
    write_json(
        root / "configs" / "import.json",
        {"source_path": "source"},
    )
    data_path = root / "data"
    data_path.mkdir(parents=True, exist_ok=True)
    if candles:
        store_candles(data_path, sheet_data)
    if marker:
        instrument = instrument_model(sheet_data)
        day = local_day(datetime.now(timezone.utc), instrument)
        write_import_day(data_path, INSTRUMENT, day)
    return JobProject(root=root, data_path=data_path, sheet=sheet_data)


def make_task(
    project: JobProject,
    *,
    strategy: str = STRATEGY_NAME,
    instrument: str = INSTRUMENT,
    configuration=None,
    code_signature=None,
    total_rounds=None,
    result_folder=None,
):
    return create_task(
        project.data_path,
        "search",
        strategy,
        instrument,
        configuration=configuration,
        code_signature=code_signature,
        total_rounds=total_rounds,
        result_folder=result_folder,
    )


def result_folder(project, task_id):
    sheet = instrument_model(project.sheet)
    day = local_day(datetime.now(timezone.utc), sheet).isoformat()
    return result_folder_path(INSTRUMENT, STRATEGY_NAME, task_id, day)


def tree_hashes(folder: Path) -> dict[str, str]:
    if not folder.exists():
        return {}
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }
