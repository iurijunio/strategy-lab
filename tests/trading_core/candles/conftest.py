import tempfile
from pathlib import Path

import duckdb
import numpy as np
import pytest

from trading_core.candles.model import Candles
from trading_core.instruments.model import Instrument

VALID_INSTRUMENT = {
    "source_folder": "ALPHA_P",
    "source_symbol": "ALPHA$P",
    "price_scale": 100,
    "tick_size": 0.25,
    "point_value": 2.5,
    "currency": "USD",
    "timezone": "Europe/Lisbon",
    "clock_offset_minutes": 120,
    "brokerage": 0.1,
    "fees": 0.05,
    "slippage_ticks": 1,
    "holdout_months": 3,
}


@pytest.fixture
def instrument():
    return Instrument(**VALID_INSTRUMENT)


def create_table(connection, columns):
    definitions = ", ".join(f'"{name}" {sql_type}' for name, sql_type, _ in columns)
    connection.execute(f"CREATE TABLE data ({definitions})")
    rows = zip(*(values for _, _, values in columns))
    with connection.appender("data") as appender:
        for row in rows:
            appender.append_row(*row)


@pytest.fixture
def write_table():
    def write(path, columns):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as temp:
            connection = duckdb.connect(":memory:", config={"temp_directory": temp})
            try:
                create_table(connection, columns)
                connection.sql("SELECT * FROM data").write_parquet(
                    str(path), compression="zstd"
                )
            finally:
                connection.close()
        return path

    return write


@pytest.fixture
def make_candles():
    def build(ts, open_, high, low, close, volume):
        return Candles(
            ts=np.array(ts, dtype="datetime64[us]"),
            open=np.array(open_, dtype=np.int64),
            high=np.array(high, dtype=np.int64),
            low=np.array(low, dtype=np.int64),
            close=np.array(close, dtype=np.int64),
            volume=np.array(volume, dtype=np.int64),
        )

    return build
