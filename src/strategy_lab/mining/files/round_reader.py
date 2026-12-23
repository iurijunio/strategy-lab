from dataclasses import dataclass

import numpy as np

from strategy_lab.mining.files.round_decode import (
    corrupted,
    line_schema,
    metadata,
    missing,
    plain_array,
    read_regions,
    read_table,
    relation_schema,
)
from strategy_lab.mining.files.round_files import (
    INTEGER_SQL,
    LINE_COLUMNS,
    round_paths,
)
from strategy_lab.mining.regions.near_copies import Line
from trading_core.candles.duckdb_session import memory_connection


@dataclass(frozen=True, slots=True)
class StoredRound:
    format_version: int
    round_key: str
    columns: tuple[str, ...]
    regions: dict[str, np.ndarray]
    lines: tuple[Line, ...]
    line_of_region: np.ndarray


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
    metadata(connection, path, "lines", round_key)
    columns, types = relation_schema(connection, path)
    line_schema(path, columns, types)
    raw = read_table(connection, path, columns, "line_index, file_row_number")
    arrays = {}
    for column in LINE_COLUMNS:
        if column.name == "reason":
            arrays["reason"] = _reason_values(path, raw)
            continue
        data = plain_array(path, raw, column.name)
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
            raise corrupted(path, "has unordered line indices")
        leader = int(arrays["leader"][cursor])
        median_fr = float(arrays["median_fr"][cursor])
        best_fr = float(arrays["best_fr"][cursor])
        member_count = int(arrays["member_count"][cursor])
        good_marker = bool(arrays["good_marker"][cursor])
        to_scan = bool(arrays["to_scan"][cursor])
        reason = arrays["reason"][cursor]
        members = []
        while cursor < total and int(arrays["line_index"][cursor]) == line_index:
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
                raise corrupted(path, "has inconsistent line fields")
            member = int(arrays["member_index"][cursor])
            if member < 0 or member >= region_count:
                raise corrupted(path, "links a line to a missing region")
            if line_of_region[member] != -1:
                raise corrupted(path, "links a region to more than one line")
            line_of_region[member] = line_index
            members.append(member)
            cursor += 1
        if member_count != len(members) or not members:
            raise corrupted(path, "has a wrong member count")
        if leader != members[0]:
            raise corrupted(path, "has a leader outside its line")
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
        raise corrupted(path, "does not link every region to a line")
    return tuple(lines), line_of_region


def read_round(folder, round_key):
    regions_path, lines_path = round_paths(folder, round_key)
    for path, label in ((regions_path, "regions"), (lines_path, "lines")):
        if not path.is_file():
            raise missing(path, label)
    with memory_connection() as connection:
        version, columns, regions = read_regions(connection, regions_path, round_key)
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
