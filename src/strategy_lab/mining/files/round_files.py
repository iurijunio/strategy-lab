from dataclasses import dataclass
import json
import os
from pathlib import Path
from urllib.parse import quote

import numpy as np

from strategy_lab.mining.planning.genes import WINDOW_START_GENE
from strategy_lab.platform.links import is_link

FORMAT_VERSION = 2
FORMAT_KEY = "slab_round_format"
KIND_KEY = "slab_round_kind"
ROUND_KEY_META = "slab_round_key"
GENES_KEY = "slab_round_genes"
KIND_REGIONS = "regions"
KIND_LINES = "lines"
TEMP_PREFIX = ".tmp-round-"
REGIONS_SUFFIX = ".regions.parquet"
LINES_SUFFIX = ".lines.parquet"
INTEGER_SQL = "BIGINT"
INT32_SQL = "INTEGER"
SMALLINT_SQL = "SMALLINT"
UTINYINT_SQL = "UTINYINT"
FLOAT_SQL = "DOUBLE"
BOOLEAN_SQL = "BOOLEAN"
STRING_SQL = "VARCHAR"
MINUTE_MAX = 1440
WEEKDAY_MASK_MAX = 127
POSITION_MAX = 9999
TRADES_MAX = 2_147_483_647


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    sql_type: str

    @property
    def numpy_dtype(self):
        if self.sql_type == INTEGER_SQL:
            return np.dtype(np.int64)
        if self.sql_type == INT32_SQL:
            return np.dtype(np.int32)
        if self.sql_type == SMALLINT_SQL:
            return np.dtype(np.int16)
        if self.sql_type == UTINYINT_SQL:
            return np.dtype(np.uint8)
        if self.sql_type == FLOAT_SQL:
            return np.dtype(np.float64)
        if self.sql_type == BOOLEAN_SQL:
            return np.dtype(np.bool_)
        if self.sql_type == STRING_SQL:
            return np.dtype(object)
        raise ValueError(f"unsupported column type: {self.sql_type}")


def fixed_stored_region_columns():
    columns = [
        Column("start", SMALLINT_SQL),
        Column("end", SMALLINT_SQL),
        Column("close", SMALLINT_SQL),
        Column("weekday_mask", UTINYINT_SQL),
        Column("net", FLOAT_SQL),
        Column("drawdown", FLOAT_SQL),
    ]
    for day in range(1, 8):
        columns.append(Column(f"weekday_trades_{day}", INT32_SQL))
    for day in range(1, 8):
        columns.append(Column(f"weekday_net_{day}", FLOAT_SQL))
    return tuple(columns)


FIXED_STORED_REGION_COLUMNS = fixed_stored_region_columns()


def gene_sql_type(gene):
    if gene.name == WINDOW_START_GENE:
        return INTEGER_SQL
    if all(type(value) is int for value in gene.values):
        return INTEGER_SQL
    return FLOAT_SQL


def stored_region_columns(round_item):
    columns = list(FIXED_STORED_REGION_COLUMNS)
    for gene in round_item.genes:
        columns.append(Column(f"position_{gene.name}", SMALLINT_SQL))
    return tuple(columns)


LINE_COLUMNS = (
    Column("line_index", INTEGER_SQL),
    Column("member_index", INTEGER_SQL),
    Column("leader", INTEGER_SQL),
    Column("median_fr", FLOAT_SQL),
    Column("best_fr", FLOAT_SQL),
    Column("member_count", INTEGER_SQL),
    Column("good_marker", BOOLEAN_SQL),
    Column("to_scan", BOOLEAN_SQL),
    Column("reason", STRING_SQL),
)


def round_file_stem(round_key):
    return quote(round_key, safe="-._~")


def round_paths(folder, round_key):
    base = Path(folder)
    stem = round_file_stem(round_key)
    return base / f"{stem}{REGIONS_SUFFIX}", base / f"{stem}{LINES_SUFFIX}"


def round_metadata(round_key, kind, genes=None):
    metadata = {
        FORMAT_KEY: str(FORMAT_VERSION),
        KIND_KEY: kind,
        ROUND_KEY_META: round_key,
    }
    if genes is not None:
        metadata[GENES_KEY] = json.dumps(genes, separators=(",", ":"))
    return metadata


def sql_identifier(name):
    return '"' + str(name).replace('"', '""') + '"'


def quote_columns(columns):
    return ", ".join(sql_identifier(column.name) for column in columns)


def cast_columns(columns):
    return ", ".join(
        f"CAST({sql_identifier(column.name)} AS {column.sql_type}) "
        f"AS {sql_identifier(column.name)}"
        for column in columns
    )


def _metadata_sql(values):
    parts = []
    for key, value in values.items():
        escaped = str(value).replace("'", "''")
        parts.append(f"{key}: '{escaped}'")
    return "{" + ", ".join(parts) + "}"


def copy_to_parquet(
    connection,
    query,
    parameters,
    target,
    metadata=None,
    compression="ZSTD",
    compression_level=9,
):
    options = f"FORMAT PARQUET, COMPRESSION {compression}"
    if compression_level is not None:
        options += f", COMPRESSION_LEVEL {int(compression_level)}"
    if metadata is not None:
        options += f", KV_METADATA {_metadata_sql(metadata)}"
    statement = f"COPY ({query}) TO ? ({options})"
    connection.execute(statement, [*parameters, str(target)])


def check_int_range(name, values, upper):
    array = np.asarray(values)
    bad = (array < 0) | (array > upper)
    if bool(np.any(bad)):
        value = int(array.flat[int(np.flatnonzero(bad)[0])])
        raise ValueError(f"{name} value {value} must be between 0 and {upper}")


def derived_fr(net, drawdown):
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        return np.ascontiguousarray(net / drawdown, dtype=np.float64)


def region_problem(start, end, close, net, drawdown, fr, weekday_nets):
    for name, values in (("start", start), ("end", end), ("close", close)):
        if values.size and (values.min() < 0 or values.max() > MINUTE_MAX):
            return f"has out of range values in '{name}'"
    if start.size and (bool(np.any(start > end)) or bool(np.any(end > close))):
        return "has regions with invalid time order"
    if net.size and not bool(np.all(np.isfinite(net))):
        return "has non-finite values in 'net'"
    if drawdown.size and (
        not bool(np.all(np.isfinite(drawdown))) or not bool(np.all(drawdown > 0))
    ):
        return "has invalid values in 'drawdown'"
    for name, values in weekday_nets:
        if values.size and not bool(np.all(np.isfinite(values))):
            return f"has non-finite values in '{name}'"
    if fr.size and not bool(np.all(np.isfinite(fr))):
        return "has non-finite values in 'fr'"
    return None


def fsync_file(path):
    with open(path, "r+b") as handle:
        os.fsync(handle.fileno())


def sync_and_replace(temporary, target):
    fsync_file(temporary)
    os.replace(temporary, target)


def remove_if_present(path):
    target = Path(path)
    try:
        if not is_link(target) and target.is_file():
            target.unlink()
    except FileNotFoundError:
        return


def remove_round_leftovers(folder):
    base = Path(folder)
    try:
        if not base.is_dir() or is_link(base):
            return ()
        entries = list(base.iterdir())
    except OSError:
        return ()
    removed = []
    for entry in entries:
        if not entry.name.startswith(TEMP_PREFIX):
            continue
        if is_link(entry) or not entry.is_file():
            continue
        try:
            entry.unlink()
        except FileNotFoundError:
            continue
        removed.append(entry)
    return tuple(removed)
