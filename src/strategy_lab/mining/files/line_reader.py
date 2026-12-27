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


def _query(connection, path, query, params, *, fetch):
    try:
        result = connection.execute(query, params)
        return getattr(result, fetch)()
    except DUCKDB_READ_ERRORS as exc:
        if programming_error(exc):
            raise
        raise_read_error(path, exc)


def read_line(folder, round_number: int, round_key: str, line_index: int):
    regions_path, lines_path = round_paths(folder, round_key)
    for path, label in ((regions_path, "regions"), (lines_path, "lines")):
        if not path.is_file():
            raise missing(path, label)
    with memory_connection() as connection:
        connection.execute("SET threads = 1")
        connection.execute("SET preserve_insertion_order = true")
        connection.execute(f"SET memory_limit = '{DUCKDB_MEMORY_LIMIT}'")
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
        (
            median_fr,
            best_fr,
            member_count,
            good_marker,
            to_scan,
            reason,
            leader,
        ) = line_row
        leader = int(leader)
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
        region_row = _query(
            connection,
            regions_path,
            f"SELECT {', '.join(selected)}, "
            f"CASE WHEN ({predicate}) THEN 1 ELSE 0 END "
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
        values = region_row[:-1]
        (
            start,
            end,
            close,
            weekday_mask,
            net,
            drawdown,
        ) = values[:6]
        weekday_trades = values[6 : 6 + 7]
        positions = values[6 + 7 :]
        start = int(start)
        end = int(end)
        close = int(close)
        mask = int(weekday_mask)
        net = float(net)
        drawdown = float(drawdown)
        trades = sum(
            int(weekday_trades[day - 1])
            for day in range(1, 8)
            if mask & (1 << (day - 1))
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
