from dataclasses import dataclass
import os
from pathlib import Path
from urllib.parse import quote

import numpy as np

from strategy_lab.platform.links import is_link

FORMAT_VERSION = 1
FORMAT_KEY = "slab_round_format"
KIND_KEY = "slab_round_kind"
ROUND_KEY_META = "slab_round_key"
KIND_REGIONS = "regions"
KIND_LINES = "lines"
TEMP_PREFIX = ".tmp-round-"
REGIONS_SUFFIX = ".regions.parquet"
LINES_SUFFIX = ".lines.parquet"
INTEGER_SQL = "BIGINT"
FLOAT_SQL = "DOUBLE"
BOOLEAN_SQL = "BOOLEAN"
STRING_SQL = "VARCHAR"


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    sql_type: str

    @property
    def numpy_dtype(self):
        if self.sql_type == INTEGER_SQL:
            return np.dtype(np.int64)
        if self.sql_type == FLOAT_SQL:
            return np.dtype(np.float64)
        if self.sql_type == BOOLEAN_SQL:
            return np.dtype(np.bool_)
        if self.sql_type == STRING_SQL:
            return np.dtype(object)
        raise ValueError(f"unsupported column type: {self.sql_type}")


def fixed_region_columns():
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
    return tuple(columns)


FIXED_REGION_COLUMNS = fixed_region_columns()


def gene_sql_type(gene):
    if gene.name == "window_start":
        return INTEGER_SQL
    if all(type(value) is int for value in gene.values):
        return INTEGER_SQL
    return FLOAT_SQL


def region_columns(round_item):
    columns = list(FIXED_REGION_COLUMNS)
    for gene in round_item.genes:
        columns.append(Column(f"gene_{gene.name}", gene_sql_type(gene)))
        columns.append(Column(f"position_{gene.name}", INTEGER_SQL))
    return tuple(columns)


LINE_COLUMNS = (
    Column("line_index", INTEGER_SQL),
    Column("member_order", INTEGER_SQL),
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


def round_metadata(round_key, kind):
    return {
        FORMAT_KEY: str(FORMAT_VERSION),
        KIND_KEY: kind,
        ROUND_KEY_META: round_key,
    }


def sql_identifier(name):
    return '"' + str(name).replace('"', '""') + '"'


def minutes_value(value):
    if isinstance(value, str):
        hours, minutes = value.split(":")
        return int(hours) * 60 + int(minutes)
    return int(value)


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
):
    options = f"FORMAT PARQUET, COMPRESSION {compression}"
    if metadata is not None:
        options += f", KV_METADATA {_metadata_sql(metadata)}"
    statement = f"COPY ({query}) TO ? ({options})"
    connection.execute(statement, [*parameters, str(target)])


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
