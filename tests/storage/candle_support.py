from dataclasses import replace
from datetime import datetime

import numpy as np

from strategy_lab.storage.candles.catalog import CatalogEntry, replace_months
from strategy_lab.storage.candles.reader import CANDLE_FORMAT_VERSION
from strategy_lab.storage.queue.models import CandleFileRef
from trading_core.candles.model import Candles
from trading_core.candles.signature import signature
from trading_core.candles.stored import write_stored

INSTRUMENT = "alpha"


def build_candles(start, count=3, shift=0):
    ts = (
        np.datetime64(start, "us") + np.arange(count) * np.timedelta64(1, "m")
    ).astype("datetime64[us]")
    values = np.arange(count, dtype=np.int64) + shift
    return Candles(
        ts=ts,
        open=10000 + values,
        high=10100 + values,
        low=9900 + values,
        close=10050 + values,
        volume=10 + values,
    )


def micros(value):
    return int(np.datetime64(value, "us").astype("int64"))


def store_month(
    data_path,
    month,
    candles,
    version=1,
    instrument=INSTRUMENT,
    **overrides,
):
    relative = f"candles/{instrument}/{month}/v{version}.parquet"
    target = data_path / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        write_stored(target, candles)
    entry = CatalogEntry(
        instrument=instrument,
        month=month,
        version=version,
        relative_path=relative,
        candle_format_version=CANDLE_FORMAT_VERSION,
        signature=signature(candles),
        candle_count=len(candles),
        first_ts=micros(candles.ts[0]),
        last_ts=micros(candles.ts[-1]),
        price_scale=100,
        timezone="America/Sao_Paulo",
        clock_offset_minutes=-180,
        origin="source",
        imported_at="2026-01-01T00:00:00+00:00",
    )
    entry = replace(entry, **overrides)
    replace_months(data_path, instrument, [entry])
    return entry


def three_months(data_path, instrument=INSTRUMENT, **overrides):
    jan = build_candles(datetime(2025, 1, 10, 9, 0))
    feb = build_candles(datetime(2025, 2, 10, 9, 0))
    mar = build_candles(datetime(2026, 3, 18, 9, 0))
    store_month(data_path, "2025-01", jan, instrument=instrument, **overrides)
    store_month(data_path, "2025-02", feb, instrument=instrument, **overrides)
    store_month(data_path, "2026-03", mar, instrument=instrument, **overrides)
    return jan, feb, mar


def signature_ref(month, file_signature):
    return CandleFileRef(
        instrument="alpha",
        month=month,
        version=1,
        relative_path=f"candles/alpha/{month}/v1.parquet",
        signature=file_signature,
        candle_format_version=1,
        candle_count=5,
        first_ts=1000,
        last_ts=5000,
        price_scale=100,
        timezone="UTC",
        clock_offset_minutes=0,
    )
