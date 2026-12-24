import tempfile
from datetime import datetime
from pathlib import Path

import duckdb

from job_support import INSTRUMENT, build_months

SOURCE_FOLDER = "ALPHA_P"
SOURCE_SYMBOL = "ALPHA$P"
SCHEMA = (
    "symbol VARCHAR, ts TIMESTAMP, open BIGINT, high BIGINT, low BIGINT, "
    "close BIGINT, volume BIGINT"
)


def _rows(extra: bool = False):
    rows = []
    for _, candles in build_months():
        for index in range(len(candles)):
            moment = candles.ts[index].astype(datetime)
            rows.append(
                (
                    SOURCE_SYMBOL,
                    moment,
                    int(candles.open[index]),
                    int(candles.high[index]),
                    int(candles.low[index]),
                    int(candles.close[index]),
                    int(candles.volume[index]),
                )
            )
    if extra:
        rows.append(
            (
                SOURCE_SYMBOL,
                datetime(2025, 1, 27, 12, 15),
                10400,
                10500,
                10300,
                10450,
                5,
            )
        )
    rows.sort(key=lambda row: (row[1], row[0]))
    return rows


def source_path(root: Path) -> Path:
    return Path(root) / "source"


def write_source(root: Path, *, extra: bool = False) -> Path:
    target = source_path(root) / SOURCE_FOLDER / "year=2025" / "data.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        connection = duckdb.connect(":memory:", config={"temp_directory": temp})
        try:
            connection.execute(f"CREATE TABLE data ({SCHEMA})")
            with connection.appender("data") as appender:
                for row in _rows(extra):
                    appender.append_row(*row)
            connection.sql("SELECT * FROM data").write_parquet(
                str(target), compression="zstd"
            )
        finally:
            connection.close()
    return target


def instrument_name() -> str:
    return INSTRUMENT
