import os
from pathlib import Path
from uuid import uuid4

import duckdb
import numpy as np

from trading_core.candles._arrays import split_nulls
from trading_core.candles.duckdb_session import memory_connection
from trading_core.candles.errors import CandleFileError
from trading_core.candles.model import Candles

COLUMNS = ("ts", "open", "high", "low", "close", "volume")
EXPECTED_TYPES = {
    "ts": "TIMESTAMP",
    "open": "BIGINT",
    "high": "BIGINT",
    "low": "BIGINT",
    "close": "BIGINT",
    "volume": "BIGINT",
}


def _remove_if_present(path: Path) -> None:
    if path.exists():
        try:
            path.unlink()
        except OSError:
            pass


def write_stored(path: Path, candles: Candles) -> None:
    target = Path(path)
    if target.exists():
        raise FileExistsError(str(target))
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    order = np.argsort(candles.ts, kind="stable")
    arrays = {
        name: np.ascontiguousarray(getattr(candles, name)[order]) for name in COLUMNS
    }
    try:
        with memory_connection() as connection:
            try:
                connection.register("candles", arrays)
                relation = connection.sql(
                    "SELECT ts, open, high, low, close, volume FROM candles ORDER BY ts"
                )
                try:
                    relation.write_parquet(str(temporary), compression="zstd")
                finally:
                    relation.close()
            except (duckdb.Error, OSError) as exc:
                raise CandleFileError(f"cannot write candle file: {exc}") from exc
        with open(temporary, "r+b") as handle:
            os.fsync(handle.fileno())
        if target.exists():
            raise FileExistsError(str(target))
        os.replace(temporary, target)
    except BaseException:
        _remove_if_present(temporary)
        raise


def read_stored(path: Path) -> Candles:
    source = Path(path)
    if not source.is_file():
        raise CandleFileError(f"candle file not found: {source}")

    with memory_connection() as connection:
        relation = None
        selected = None
        try:
            try:
                relation = connection.read_parquet(str(source))
            except (duckdb.Error, OSError) as exc:
                raise CandleFileError(f"cannot read candle file: {exc}") from exc
            columns = list(relation.columns)
            if len(columns) != len(COLUMNS) or set(columns) != set(COLUMNS):
                raise CandleFileError(f"unexpected candle columns: {columns}")
            types = {name: str(item) for name, item in zip(columns, relation.types)}
            for name in COLUMNS:
                if types.get(name) != EXPECTED_TYPES[name]:
                    raise CandleFileError(f"wrong type for {name}: {types.get(name)}")
            try:
                selected = relation.project(", ".join(COLUMNS))
                raw = selected.fetchnumpy()
            except (duckdb.Error, OSError) as exc:
                raise CandleFileError(f"cannot read candle file: {exc}") from exc
        finally:
            if selected is not None:
                selected.close()
            if relation is not None:
                relation.close()

    arrays = {}
    for name in COLUMNS:
        data, mask = split_nulls(raw[name])
        if mask.any():
            raise CandleFileError(f"null values in {name}")
        if name == "ts":
            arrays[name] = np.asarray(data).astype("datetime64[us]", copy=False)
        else:
            arrays[name] = np.ascontiguousarray(data).astype(np.int64, copy=False)
    ts = arrays["ts"]
    if len(ts) > 1 and np.any(ts[1:] <= ts[:-1]):
        raise CandleFileError("candles are not sorted")
    try:
        return Candles(**arrays)
    except ValueError as exc:
        raise CandleFileError(f"malformed candles: {exc}") from exc
