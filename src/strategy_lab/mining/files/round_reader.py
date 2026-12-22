from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np

from strategy_lab.errors import SlabError
from strategy_lab.mining.regions.near_copies import Line
from strategy_lab.mining.files.round_files import (
    FIXED_REGION_COLUMNS,
    FLOAT_SQL,
    FORMAT_KEY,
    FORMAT_VERSION,
    INTEGER_SQL,
    KIND_KEY,
    KIND_LINES,
    KIND_REGIONS,
    LINE_COLUMNS,
    ROUND_KEY_META,
    round_paths,
    sql_identifier,
)
from trading_core.candles.duckdb_session import memory_connection

CORRUPTED_HINT = "Delete the round files and run the round again."
NOT_FOUND_HINT = "Run the round again to store its files."
VERSION_HINT = "Use the program version that wrote the round."


@dataclass(frozen=True, slots=True)
class StoredRound:
    format_version: int
    round_key: str
    columns: tuple[str, ...]
    regions: dict[str, np.ndarray]
    lines: tuple[Line, ...]
    line_of_region: np.ndarray


def _missing(path, label):
    return SlabError(
        "round_file_not_found",
        f"Stored {label} file not found: '{path}'.",
        NOT_FOUND_HINT,
        file=str(path),
    )


def _corrupted(path, reason):
    return SlabError(
        "round_file_corrupted",
        f"Stored round file '{path}' {reason}.",
        CORRUPTED_HINT,
        file=str(path),
    )


def _unsupported(path, version):
    return SlabError(
        "round_format_unsupported",
        f"Stored round file '{path}' uses format version {version}, "
        f"expected {FORMAT_VERSION}.",
        VERSION_HINT,
        file=str(path),
    )


def _decode(value):
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


def _metadata(connection, path, kind, round_key):
    try:
        rows = connection.execute(
            "SELECT key, value FROM parquet_kv_metadata(?)", [str(path)]
        ).fetchall()
    except (duckdb.Error, OSError) as exc:
        raise _corrupted(path, f"cannot be read: {exc}") from None
    values = {}
    for key, value in rows:
        values[_decode(key)] = _decode(value)
    if FORMAT_KEY not in values or KIND_KEY not in values:
        raise _corrupted(path, "is not a stored round file")
    try:
        version = int(values[FORMAT_KEY])
    except ValueError:
        raise _corrupted(path, "has an invalid format version") from None
    if version != FORMAT_VERSION:
        raise _unsupported(path, values[FORMAT_KEY])
    if values[KIND_KEY] != kind:
        raise _corrupted(path, f"is not a stored {kind} file")
    if values.get(ROUND_KEY_META) != round_key:
        raise _corrupted(path, "belongs to another round")
    return version


def _relation_schema(connection, path):
    try:
        relation = connection.read_parquet(str(path))
    except (duckdb.Error, OSError) as exc:
        raise _corrupted(path, f"cannot be read: {exc}") from None
    try:
        columns = tuple(str(name) for name in relation.columns)
        types = tuple(str(item) for item in relation.types)
    finally:
        relation.close()
    return columns, types


def _read_table(connection, path, columns, order_by):
    selected = ", ".join(sql_identifier(name) for name in columns)
    try:
        raw = connection.execute(
            f"SELECT {selected} FROM read_parquet(?, filename=true, "
            f"file_row_number=true) ORDER BY {order_by}",
            [str(path)],
        ).fetchnumpy()
    except (duckdb.Error, OSError) as exc:
        raise _corrupted(path, f"cannot be read: {exc}") from None
    return raw


def _plain_array(path, raw, name):
    data = raw[name]
    if np.ma.isMaskedArray(data):
        mask = np.ma.getmaskarray(data)
        if np.any(mask):
            raise _corrupted(path, f"has null values in '{name}'")
        return np.asarray(data.filled(None)), mask
    return np.asarray(data), np.zeros(data.shape, dtype=np.bool_)


def _region_schema(path, columns, types):
    expected = {column.name: column.sql_type for column in FIXED_REGION_COLUMNS}
    found = dict(zip(columns, types))
    for name, sql_type in expected.items():
        if found.get(name) != sql_type:
            raise _corrupted(path, f"has a wrong or missing column '{name}'")
    gene_names = set()
    position_names = set()
    for name, sql_type in found.items():
        if name in expected:
            continue
        if name.startswith("gene_") and len(name) > len("gene_"):
            if sql_type not in (INTEGER_SQL, FLOAT_SQL):
                raise _corrupted(path, f"has a wrong type for '{name}'")
            gene_names.add(name[len("gene_") :])
        elif name.startswith("position_") and len(name) > len("position_"):
            if sql_type != INTEGER_SQL:
                raise _corrupted(path, f"has a wrong type for '{name}'")
            position_names.add(name[len("position_") :])
        else:
            raise _corrupted(path, f"has an unknown column '{name}'")
    if gene_names != position_names:
        raise _corrupted(path, "has unmatched gene and position columns")
    return found


def _read_regions(connection, path, round_key):
    version = _metadata(connection, path, KIND_REGIONS, round_key)
    columns, types = _relation_schema(connection, path)
    schema = _region_schema(path, columns, types)
    raw = _read_table(connection, path, columns, "file_row_number")
    regions = {}
    for name in columns:
        data, _ = _plain_array(path, raw, name)
        sql_type = schema[name]
        if sql_type == INTEGER_SQL:
            regions[name] = np.ascontiguousarray(data, dtype=np.int64)
        else:
            regions[name] = np.ascontiguousarray(data, dtype=np.float64)
    return version, columns, regions


def _line_schema(path, columns, types):
    expected = {column.name: column.sql_type for column in LINE_COLUMNS}
    if set(columns) != set(expected):
        raise _corrupted(path, "has wrong or missing columns")
    for name, sql_type in zip(columns, types):
        if expected.get(name) != sql_type:
            raise _corrupted(path, f"has a wrong type for '{name}'")


def _reason_values(path, raw):
    data = raw["reason"]
    if np.ma.isMaskedArray(data):
        mask = np.ma.getmaskarray(data)
        filled = data.filled(None)
        return [
            None if mask[index] else str(filled[index]) for index in range(len(mask))
        ]
    return [None if value is None else str(value) for value in np.asarray(data)]


def _read_lines(connection, path, round_key, region_count):
    _metadata(connection, path, KIND_LINES, round_key)
    columns, types = _relation_schema(connection, path)
    _line_schema(path, columns, types)
    order = "line_index, member_order, file_row_number"
    raw = _read_table(connection, path, columns, order)
    arrays = {}
    for column in LINE_COLUMNS:
        if column.name == "reason":
            arrays["reason"] = _reason_values(path, raw)
            continue
        data, _ = _plain_array(path, raw, column.name)
        if column.name in ("good_marker", "to_scan"):
            arrays[column.name] = np.asarray(data, dtype=np.bool_)
        elif column.sql_type == INTEGER_SQL:
            arrays[column.name] = np.asarray(data, dtype=np.int64)
        else:
            arrays[column.name] = np.asarray(data, dtype=np.float64)
    total = len(arrays["line_index"])
    line_of_region = np.full(region_count, -1, dtype=np.int64)
    lines = []
    cursor = 0
    while cursor < total:
        line_index = int(arrays["line_index"][cursor])
        if line_index != len(lines):
            raise _corrupted(path, "has unordered line indices")
        leader = int(arrays["leader"][cursor])
        median_fr = float(arrays["median_fr"][cursor])
        best_fr = float(arrays["best_fr"][cursor])
        member_count = int(arrays["member_count"][cursor])
        good_marker = bool(arrays["good_marker"][cursor])
        to_scan = bool(arrays["to_scan"][cursor])
        reason = arrays["reason"][cursor]
        members = []
        while cursor < total and int(arrays["line_index"][cursor]) == line_index:
            if int(arrays["member_order"][cursor]) != len(members):
                raise _corrupted(path, "has unordered line members")
            same = (
                int(arrays["leader"][cursor]) == leader
                and float(arrays["median_fr"][cursor]) == median_fr
                and float(arrays["best_fr"][cursor]) == best_fr
                and int(arrays["member_count"][cursor]) == member_count
                and bool(arrays["good_marker"][cursor]) == good_marker
                and bool(arrays["to_scan"][cursor]) == to_scan
                and arrays["reason"][cursor] == reason
            )
            if not same:
                raise _corrupted(path, "has inconsistent line fields")
            member = int(arrays["member_index"][cursor])
            if member < 0 or member >= region_count:
                raise _corrupted(path, "links a line to a missing region")
            if line_of_region[member] != -1:
                raise _corrupted(path, "links a region to more than one line")
            line_of_region[member] = line_index
            members.append(member)
            cursor += 1
        if member_count != len(members) or not members:
            raise _corrupted(path, "has a wrong member count")
        if leader != members[0]:
            raise _corrupted(path, "has a leader outside its line")
        lines.append(
            Line(
                leader=leader,
                members=tuple(members),
                median_fr=median_fr,
                best_fr=best_fr,
                member_count=member_count,
                good_marker=good_marker,
                to_scan=to_scan,
                reason=reason,
            )
        )
    if region_count and np.any(line_of_region < 0):
        raise _corrupted(path, "does not link every region to a line")
    return tuple(lines), line_of_region


def read_round(folder, round_key):
    regions_path, lines_path = round_paths(folder, round_key)
    for path, label in ((regions_path, "regions"), (lines_path, "lines")):
        if not path.is_file():
            raise _missing(path, label)
    with memory_connection() as connection:
        version, columns, regions = _read_regions(connection, regions_path, round_key)
        count = len(regions[columns[0]])
        lines, line_of_region = _read_lines(connection, lines_path, round_key, count)
    return StoredRound(
        format_version=version,
        round_key=round_key,
        columns=columns,
        regions=regions,
        lines=lines,
        line_of_region=line_of_region,
    )
