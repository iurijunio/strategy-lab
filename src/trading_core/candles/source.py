from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path

import duckdb
import numpy as np

from trading_core.candles._arrays import split_nulls, to_micros
from trading_core.candles.duckdb_session import memory_connection
from trading_core.candles.errors import CandleFileError
from trading_core.candles.model import FIELDS, Candles
from trading_core.candles.validate import validate_rows
from trading_core.instruments.model import Instrument

REQUIRED_COLUMNS = (
    "symbol",
    "ts",
    "open",
    "high",
    "low",
    "close",
    "volume",
)
INTEGER_TYPES = frozenset(
    {
        "TINYINT",
        "SMALLINT",
        "INTEGER",
        "BIGINT",
        "UTINYINT",
        "USMALLINT",
        "UINTEGER",
        "UBIGINT",
    }
)


def _validate_schema(relation) -> None:
    columns = list(relation.columns)
    types = {name: str(item) for name, item in zip(columns, relation.types)}
    missing = [name for name in REQUIRED_COLUMNS if name not in types]
    if missing:
        raise CandleFileError(f"missing source columns: {', '.join(missing)}")
    if types["symbol"] != "VARCHAR":
        raise CandleFileError(
            f"source column symbol must be string, got {types['symbol']}"
        )
    if types["ts"] != "TIMESTAMP":
        raise CandleFileError(
            f"source column ts must be timestamp without timezone, got {types['ts']}"
        )
    for name in ("open", "high", "low", "close", "volume"):
        if types[name] not in INTEGER_TYPES:
            raise CandleFileError(
                f"source column {name} must be integer, got {types[name]}"
            )


def _to_int64(values: np.ndarray, name: str) -> np.ndarray:
    array = np.asarray(values)
    if array.dtype.kind not in {"i", "u"}:
        raise CandleFileError(f"source column {name} is not integer")
    if array.dtype.kind == "u" and array.size:
        if int(array.max()) > np.iinfo(np.int64).max:
            raise CandleFileError(f"source column {name} overflows int64")
    return array.astype(np.int64, copy=False)


def _read_file(
    connection: duckdb.DuckDBPyConnection, path: Path
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    try:
        relation = connection.read_parquet(str(path))
        _validate_schema(relation)
        raw = relation.project(", ".join(REQUIRED_COLUMNS)).fetchnumpy()
    except (duckdb.Error, OSError) as exc:
        raise CandleFileError(f"cannot read source candles: {exc}") from exc
    columns = {}
    for name in REQUIRED_COLUMNS:
        values, nulls = split_nulls(raw[name])
        if name == "ts":
            values = values.astype("datetime64[us]")
            values[nulls] = np.datetime64("NaT", "us")
        elif name == "symbol":
            values = np.asarray(values, dtype=object)
        else:
            values = _to_int64(np.where(nulls, values.dtype.type(0), values), name)
        columns[name] = (values, nulls)
    return columns


def read_source(
    paths: Iterable[Path],
    instrument: Instrument,
    start: date | datetime | None = None,
    *,
    end: date | datetime,
) -> Candles:
    path_list = [Path(path) for path in paths]
    if not path_list:
        raise CandleFileError("no source files provided")
    with memory_connection() as connection:
        files = [_read_file(connection, path) for path in path_list]
    arrays = {
        name: np.concatenate([columns[name][0] for columns in files])
        for name in REQUIRED_COLUMNS
    }
    nulls = {
        name: np.concatenate([columns[name][1] for columns in files])
        for name in REQUIRED_COLUMNS
    }

    window = arrays["ts"] < to_micros(end)
    if start is not None:
        window &= arrays["ts"] >= to_micros(start)
    selected = np.flatnonzero(window | nulls["ts"])
    selected = selected[np.argsort(arrays["ts"][selected], kind="stable")]
    arrays = {name: values[selected] for name, values in arrays.items()}
    nulls = {name: mask[selected] for name, mask in nulls.items()}

    validate_rows(instrument, arrays, nulls)
    return Candles(**{name: arrays[name] for name in FIELDS})
