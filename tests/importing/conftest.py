import hashlib
import tempfile
from pathlib import Path

import duckdb
import numpy as np
import pytest

from trading_core.instruments.model import Instrument

SHEET = {
    "source_folder": "ALPHA_P",
    "source_symbol": "ALPHA$P",
    "price_scale": 100,
    "tick_size": 0.25,
    "point_value": 2.5,
    "currency": "USD",
    "timezone": "UTC",
    "clock_offset_minutes": -180,
    "brokerage": 0.1,
    "fees": 0.05,
    "slippage_ticks": 1,
    "holdout_months": 6,
}

COLUMNS = [
    ("symbol", "VARCHAR"),
    ("ts", "TIMESTAMP"),
    ("open", "BIGINT"),
    ("high", "BIGINT"),
    ("low", "BIGINT"),
    ("close", "BIGINT"),
    ("volume", "BIGINT"),
]


def hash_tree(root):
    root = Path(root)
    if not root.exists():
        return {}
    result = {}
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        result[path.relative_to(root).as_posix()] = digest
    return result


def write_parquet_columns(path, columns):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    definitions = ", ".join(f'"{name}" {sql_type}' for name, sql_type, _ in columns)
    rows = zip(*(values for _, _, values in columns))
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        connection = duckdb.connect(":memory:", config={"temp_directory": temp})
        try:
            connection.execute(f"CREATE TABLE data ({definitions})")
            with connection.appender("data") as appender:
                for row in rows:
                    appender.append_row(*row)
            connection.sql("SELECT * FROM data").write_parquet(
                str(path), compression="zstd"
            )
        finally:
            connection.close()


class SourceTree:
    def __init__(self, root):
        self.root = Path(root)

    def folder(self, instrument):
        return self.root / instrument.source_folder

    def path(self, instrument, year, name="data.parquet"):
        return self.folder(instrument) / f"year={year}" / name

    def row(
        self,
        ts,
        open_=10000,
        high=10025,
        low=9975,
        close=10000,
        volume=1,
        symbol="ALPHA$P",
    ):
        return (symbol, ts, open_, high, low, close, volume)

    def write(self, instrument, year, rows, name="data.parquet"):
        path = self.path(instrument, year, name)
        columns = [
            (column_name, sql_type, [row[index] for row in rows])
            for index, (column_name, sql_type) in enumerate(COLUMNS)
        ]
        write_parquet_columns(path, columns)
        return path

    def hashes(self, instrument):
        return hash_tree(self.folder(instrument))


@pytest.fixture
def instrument():
    return Instrument(**SHEET)


@pytest.fixture
def source(tmp_path):
    return SourceTree(tmp_path / "source")


@pytest.fixture
def data_path(tmp_path):
    path = tmp_path / "data"
    path.mkdir()
    return path


@pytest.fixture
def file_hashes():
    return hash_tree


@pytest.fixture
def micros():
    return lambda value: int(np.datetime64(value, "us").astype("int64"))
