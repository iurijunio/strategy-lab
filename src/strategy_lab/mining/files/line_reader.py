import json
import math

from strategy_lab.mining.files.results_query import RESERVED_GENES, _invalid_predicate
from strategy_lab.mining.files.results_reader import _row_to_line
from strategy_lab.mining.files.results_sql import DUCKDB_MEMORY_LIMIT, _validate_lines
from strategy_lab.mining.files.round_decode import (
    DUCKDB_READ_ERRORS,
    corrupted,
    line_schema,
    metadata,
    missing,
    parse_genes,
    programming_error,
    raise_read_error,
    region_schema,
    relation_schema,
)
from strategy_lab.mining.files.round_files import round_paths, sql_identifier
from trading_core.candles.duckdb_session import memory_connection

REGION_BATCH = 500


def _query(connection, path, query, params, *, fetch):
    try:
        result = connection.execute(query, params)
        return getattr(result, fetch)()
    except DUCKDB_READ_ERRORS as exc:
        if programming_error(exc):
            raise
        raise_read_error(path, exc)


def _paths(folder, round_key):
    regions_path, lines_path = round_paths(folder, round_key)
    for path, label in ((regions_path, "regions"), (lines_path, "lines")):
        if not path.is_file():
            raise missing(path, label)
    return regions_path, lines_path


def _validate_round(connection, regions_path, lines_path, round_key):
    _, region_meta = metadata(connection, regions_path, "regions", round_key)
    genes = parse_genes(regions_path, region_meta)
    names = {name for name, _ in genes}
    for name in RESERVED_GENES:
        if name not in names:
            raise corrupted(regions_path, f"has no '{name}' gene metadata")
    columns, types = relation_schema(connection, regions_path)
    region_schema(regions_path, columns, types, genes)
    metadata(connection, lines_path, "lines", round_key)
    line_columns, line_types = relation_schema(connection, lines_path)
    line_schema(lines_path, line_columns, line_types)
    region_count = int(
        _query(
            connection,
            regions_path,
            "SELECT COUNT(*) FROM read_parquet(?)",
            [str(regions_path)],
            fetch="fetchone",
        )[0]
    )
    counts = _query(
        connection,
        lines_path,
        "SELECT COUNT(*), COUNT(member_index), COUNT(DISTINCT member_index) "
        "FROM read_parquet(?)",
        [str(lines_path)],
        fetch="fetchone",
    )
    total, non_null, distinct = (int(value) for value in counts)
    if total != non_null or total != region_count or distinct != region_count:
        raise corrupted(lines_path, "has members that do not match its regions")
    expected_lines = _validate_lines(connection, lines_path, region_count)
    return genes, region_count, expected_lines


def _region_select(genes):
    fixed = [
        "start",
        "end",
        "close",
        "weekday_mask",
        "net",
        "drawdown",
    ]
    fixed.extend(f"weekday_trades_{day}" for day in range(1, 8))
    selected = [f"r.{sql_identifier(name)}" for name in fixed]
    selected.extend(f"r.{sql_identifier(f'position_{name}')}" for name, _ in genes)
    predicate = _invalid_predicate(genes)
    selected.append(f"CASE WHEN ({predicate}) THEN 1 ELSE 0 END")
    return selected


def _build_line(
    round_number,
    round_key,
    line_index,
    line_row,
    region_values,
    genes,
    lines_path,
):
    median_fr, best_fr, member_count, good_marker, to_scan, reason = line_row
    start, end, close, weekday_mask, net, drawdown = region_values[:6]
    weekday_trades = region_values[6:13]
    positions = region_values[13:]
    start = int(start)
    end = int(end)
    close = int(close)
    mask = int(weekday_mask)
    net = float(net)
    drawdown = float(drawdown)
    trades = sum(
        int(weekday_trades[day - 1]) for day in range(1, 8) if mask & (1 << (day - 1))
    )
    parameters = {}
    stop_value = None
    target_value = None
    for (name, table), position in zip(genes, positions):
        index = int(position)
        raw = table[index]
        value = float(raw) if table.dtype.kind == "f" else int(raw)
        if name == "stop":
            stop_value = value
        elif name == "target":
            target_value = value
        elif name == "window_start":
            continue
        else:
            parameters[name] = value
    if (
        not math.isfinite(float(median_fr))
        or not math.isfinite(float(best_fr))
        or stop_value is None
        or target_value is None
    ):
        raise corrupted(lines_path, "has invalid line fields")
    row = (
        int(round_number),
        str(round_key),
        int(line_index),
        float(median_fr),
        float(best_fr),
        json.dumps(parameters, ensure_ascii=False),
        json.dumps(stop_value, ensure_ascii=False),
        json.dumps(target_value, ensure_ascii=False),
        start,
        end,
        close,
        mask,
        trades,
        net,
        drawdown,
        int(member_count),
        bool(good_marker),
        bool(to_scan),
        None if reason is None else str(reason),
    )
    return _row_to_line(row)


def read_line(folder, round_number: int, round_key: str, line_index: int):
    regions_path, lines_path = _paths(folder, round_key)
    with memory_connection() as connection:
        connection.execute("SET threads = 1")
        connection.execute("SET preserve_insertion_order = true")
        connection.execute(f"SET memory_limit = '{DUCKDB_MEMORY_LIMIT}'")
        genes, _, expected_lines = _validate_round(
            connection, regions_path, lines_path, round_key
        )
        if line_index < 0 or line_index >= expected_lines:
            return None
        line_row = _query(
            connection,
            lines_path,
            "SELECT median_fr, best_fr, member_count, good_marker, to_scan, "
            "reason, leader FROM read_parquet(?, file_row_number=true) "
            "WHERE line_index = ? ORDER BY file_row_number LIMIT 1",
            [str(lines_path), int(line_index)],
            fetch="fetchone",
        )
        if line_row is None:
            raise corrupted(lines_path, "is missing a stored line")
        leader = int(line_row[-1])
        selected = _region_select(genes)
        region_row = _query(
            connection,
            regions_path,
            f"SELECT {', '.join(selected)} "
            "FROM read_parquet(?, file_row_number=true) AS r "
            "WHERE r.file_row_number = ?",
            [str(regions_path), leader],
            fetch="fetchone",
        )
        if region_row is None:
            raise corrupted(regions_path, "links a line to a missing region")
        bad = region_row[-1]
        if bad is None or int(bad) != 0:
            raise corrupted(regions_path, "has invalid region values")
        return _build_line(
            round_number,
            round_key,
            line_index,
            line_row[:-1],
            region_row[:-1],
            genes,
            lines_path,
        )


def read_round_lines(
    folder, round_number: int, round_key: str, *, marked_only: bool = False
):
    regions_path, lines_path = _paths(folder, round_key)
    with memory_connection() as connection:
        connection.execute("SET threads = 1")
        connection.execute("SET preserve_insertion_order = true")
        connection.execute(f"SET memory_limit = '{DUCKDB_MEMORY_LIMIT}'")
        genes, _, _ = _validate_round(connection, regions_path, lines_path, round_key)
        where = "WHERE to_scan = true " if marked_only else ""
        line_rows = _query(
            connection,
            lines_path,
            "SELECT line_index, median_fr, best_fr, member_count, good_marker, "
            "to_scan, reason, leader FROM read_parquet(?, file_row_number=true) "
            f"{where}GROUP BY line_index, median_fr, best_fr, member_count, "
            "good_marker, to_scan, reason, leader ORDER BY line_index",
            [str(lines_path)],
            fetch="fetchall",
        )
        leaders = sorted({int(row[-1]) for row in line_rows})
        regions = {}
        selected = _region_select(genes)
        for start in range(0, len(leaders), REGION_BATCH):
            batch = leaders[start : start + REGION_BATCH]
            marks = ", ".join("?" for _ in batch)
            rows = _query(
                connection,
                regions_path,
                f"SELECT r.file_row_number, {', '.join(selected)} "
                "FROM read_parquet(?, file_row_number=true) AS r "
                f"WHERE r.file_row_number IN ({marks})",
                [str(regions_path), *batch],
                fetch="fetchall",
            )
            for row in rows:
                if row[0] is not None:
                    regions[int(row[0])] = row[1:]
        result = []
        for line_row in line_rows:
            leader = int(line_row[-1])
            region_row = regions.get(leader)
            if region_row is None:
                raise corrupted(regions_path, "links a line to a missing region")
            bad = region_row[-1]
            if bad is None or int(bad) != 0:
                raise corrupted(regions_path, "has invalid region values")
            result.append(
                _build_line(
                    round_number,
                    round_key,
                    int(line_row[0]),
                    line_row[1:-1],
                    region_row[:-1],
                    genes,
                    lines_path,
                )
            )
        return result
