from dataclasses import dataclass
import json
import os
from pathlib import Path
import re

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


_TIMEFRAME = re.compile(r"M([1-9][0-9]{0,3})")
_TOKEN = re.compile(r"[a-z][a-z0-9_]*")


def parse_round_key(round_key):
    if not isinstance(round_key, str):
        raise ValueError("round key must be text")
    parts = round_key.split(":")
    if len(parts) != 5:
        raise ValueError(f"round key must have five parts: {round_key!r}")
    timeframe, direction, stop_type, target_type, exit_mode = parts
    match = _TIMEFRAME.fullmatch(timeframe)
    if match is None or not 1 <= int(match.group(1)) <= 1440:
        raise ValueError(f"invalid timeframe in round key: {timeframe!r}")
    for value in (direction, stop_type, target_type, exit_mode):
        if _TOKEN.fullmatch(value) is None:
            raise ValueError(f"invalid field in round key: {value!r}")
    return timeframe, direction, stop_type, target_type, exit_mode


def round_file_stem(round_key):
    _, direction, stop_type, target_type, exit_mode = parse_round_key(round_key)
    parts = [direction, stop_type]
    if target_type != "stop_multiple":
        parts.append(target_type)
    parts.append(exit_mode)
    return "-".join(parts)


def round_folder(folder, round_key):
    timeframe, *_ = parse_round_key(round_key)
    return Path(folder) / timeframe


def prepare_round_folder(folder, round_key):
    base = Path(folder)
    timeframe_dir = round_folder(base, round_key)
    if not os.path.lexists(base):
        try:
            base.mkdir(parents=True)
        except FileExistsError:
            pass
    if is_link(base) or not base.is_dir():
        raise OSError(f"task folder is not a plain directory: {base}")
    if os.path.lexists(timeframe_dir):
        if is_link(timeframe_dir) or not timeframe_dir.is_dir():
            raise OSError(f"timeframe folder is not a plain directory: {timeframe_dir}")
    else:
        try:
            timeframe_dir.mkdir()
        except FileExistsError:
            pass
        if is_link(timeframe_dir) or not timeframe_dir.is_dir():
            raise OSError(f"timeframe folder is not a plain directory: {timeframe_dir}")
    return timeframe_dir


def round_paths(folder, round_key):
    base = Path(folder)
    timeframe, *_ = parse_round_key(round_key)
    stem = round_file_stem(round_key)
    directory = base / timeframe
    if os.path.lexists(directory) and (is_link(directory) or not directory.is_dir()):
        raise ValueError(f"round folder is not a plain directory: {directory}")
    return (
        directory / f"{stem}{REGIONS_SUFFIX}",
        directory / f"{stem}{LINES_SUFFIX}",
    )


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


def _remove_temp_files(folder):
    try:
        entries = list(Path(folder).iterdir())
    except OSError:
        return []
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
        except OSError:
            continue
        removed.append(entry)
    return removed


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
        if is_link(entry):
            continue
        if entry.is_dir():
            removed.extend(_remove_temp_files(entry))
        elif entry.name.startswith(TEMP_PREFIX) and entry.is_file():
            try:
                entry.unlink()
            except OSError:
                continue
            removed.append(entry)
    return tuple(removed)
