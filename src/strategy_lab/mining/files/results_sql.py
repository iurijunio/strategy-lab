import math
from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.mining.files.results_query import (
    RESERVED_GENES,
    _gene_expression,
    _invalid_predicate,
    _line_query,
    _parameters_expression,
    _region_select,
    _trades_expression,
)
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
from strategy_lab.mining.files.round_errors import MEMORY_ERRORS
from strategy_lab.mining.files.round_files import (
    round_paths,
    sql_identifier,
)

ROUND_CODES = frozenset(
    {"round_file_not_found", "round_file_corrupted", "round_format_unsupported"}
)
PREFIXED_CODES = ROUND_CODES | {"query_memory_limit"}
CREATE_TABLE_SQL = """
CREATE TEMP TABLE results (
    round_number INTEGER,
    round_key VARCHAR,
    line_index BIGINT,
    median_fr DOUBLE,
    best_fr DOUBLE,
    parameters_json VARCHAR,
    stop_text VARCHAR,
    target_text VARCHAR,
    start_minute BIGINT,
    end_minute BIGINT,
    close_minute BIGINT,
    weekday_mask BIGINT,
    trades BIGINT,
    net DOUBLE,
    drawdown DOUBLE,
    members BIGINT,
    good_marker BOOLEAN,
    to_scan BOOLEAN,
    reason VARCHAR
)
"""
DUCKDB_MEMORY_LIMIT = "128MB"


def _fetchone(connection, query, params, path):
    try:
        return connection.execute(query, params).fetchone()
    except DUCKDB_READ_ERRORS as exc:
        if programming_error(exc):
            raise
        raise_read_error(path, exc)


def _validate_lines(connection, lines_path: Path, region_count: int) -> int:
    result = connection.cursor()
    try:
        try:
            result_rows = result.execute(
                "SELECT line_index, leader, median_fr, best_fr, member_count, "
                "good_marker, to_scan, reason, COUNT(*) AS rows_in_line, "
                "SUM(CASE WHEN member_index = leader THEN 1 ELSE 0 END) "
                "AS leader_rows, MIN(member_index) AS min_member, "
                "MAX(member_index) AS max_member, "
                "ARG_MIN(member_index, file_row_number) AS first_member "
                "FROM read_parquet(?, file_row_number=true) "
                "GROUP BY line_index, leader, median_fr, best_fr, member_count, "
                "good_marker, to_scan, reason ORDER BY line_index",
                [str(lines_path)],
            )
        except DUCKDB_READ_ERRORS as exc:
            if programming_error(exc):
                raise
            raise_read_error(lines_path, exc)
        expected = 0
        while True:
            try:
                batch = result_rows.fetchmany(2000)
            except DUCKDB_READ_ERRORS as exc:
                if programming_error(exc):
                    raise
                raise_read_error(lines_path, exc)
            if not batch:
                break
            for row in batch:
                (
                    line_index,
                    leader,
                    median_fr,
                    best_fr,
                    member_count,
                    good_marker,
                    to_scan,
                    reason,
                    rows_in_line,
                    leader_rows,
                    min_member,
                    max_member,
                    first_member,
                ) = row
                if None in (
                    line_index,
                    leader,
                    median_fr,
                    best_fr,
                    member_count,
                    good_marker,
                    to_scan,
                    first_member,
                ):
                    raise corrupted(lines_path, "has null values in line fields")
                if int(line_index) != expected:
                    raise corrupted(
                        lines_path, "has unordered or inconsistent line fields"
                    )
                if int(member_count) < 1 or int(rows_in_line) != int(member_count):
                    raise corrupted(lines_path, "has a wrong member count")
                if int(leader_rows) != 1:
                    raise corrupted(lines_path, "links a line to a wrong leader")
                if int(first_member) != int(leader):
                    raise corrupted(lines_path, "has a leader outside its line")
                if int(leader) < 0 or int(leader) >= region_count:
                    raise corrupted(lines_path, "links a line to a missing region")
                if min_member is None or max_member is None:
                    raise corrupted(lines_path, "has null member positions")
                if int(min_member) < 0 or int(max_member) >= region_count:
                    raise corrupted(lines_path, "links a region to a missing line")
                if not math.isfinite(float(median_fr)) or not math.isfinite(
                    float(best_fr)
                ):
                    raise corrupted(lines_path, "has non-finite line values")
                expected += 1
    finally:
        try:
            result.close()
        except DUCKDB_READ_ERRORS:
            pass
    return expected


def _load_round(connection, folder: Path, round_number: int, round_key: str) -> int:
    regions_path, lines_path = round_paths(folder, round_key)
    for path, label in ((regions_path, "regions"), (lines_path, "lines")):
        if not path.is_file():
            raise missing(path, label)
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
        _fetchone(
            connection,
            "SELECT COUNT(*) FROM read_parquet(?)",
            [str(regions_path)],
            regions_path,
        )[0]
    )
    total, non_null, distinct = _fetchone(
        connection,
        "SELECT COUNT(*), COUNT(member_index), COUNT(DISTINCT member_index) "
        "FROM read_parquet(?)",
        [str(lines_path)],
        lines_path,
    )
    if (
        int(total) != int(non_null)
        or int(total) != region_count
        or int(distinct) != region_count
    ):
        raise corrupted(lines_path, "has members that do not match its regions")
    expected_lines = _validate_lines(connection, lines_path, region_count)
    sums = [
        f"SUM(CAST(r.{sql_identifier(f'position_{name}')} AS DOUBLE))"
        for name, _ in genes
    ]
    sum_columns = [
        "start",
        "end",
        "close",
        "weekday_mask",
        "net",
        "drawdown",
        *(f"weekday_trades_{day}" for day in range(1, 8)),
        *(f"weekday_net_{day}" for day in range(1, 8)),
    ]
    sums.extend(
        f"SUM(CAST(r.{sql_identifier(name)} AS DOUBLE))" for name in sum_columns
    )
    invalid_query = (
        "SELECT COUNT(*), "
        "SUM(CASE WHEN "
        f"{_invalid_predicate(genes)} THEN 1 ELSE 0 END), "
        + ", ".join(sums)
        + " FROM read_parquet(?, file_row_number=true) AS r"
    )
    row = _fetchone(
        connection,
        invalid_query,
        [str(regions_path)],
        regions_path,
    )
    invalid = 0 if row[1] is None else int(row[1])
    if invalid:
        raise corrupted(regions_path, "has invalid region values")
    params_expr = _parameters_expression(genes)
    stop_expr = _gene_expression(genes, "stop", regions_path)
    target_expr = _gene_expression(genes, "target", regions_path)
    insert_query = (
        "INSERT INTO results SELECT ?::INTEGER, ?::VARCHAR, l.line_index, "
        "l.median_fr, l.best_fr, "
        f"{params_expr}, {stop_expr}, {target_expr}, "
        f"r.{sql_identifier('start')}, r.{sql_identifier('end')}, "
        f"r.{sql_identifier('close')}, r.{sql_identifier('weekday_mask')}, "
        f"{_trades_expression()}, r.{sql_identifier('net')}, "
        f"r.{sql_identifier('drawdown')}, l.member_count, "
        "l.good_marker, l.to_scan, l.reason "
        f"FROM ({_line_query()}) AS l JOIN (SELECT {_region_select(genes)} "
        "FROM read_parquet(?, file_row_number=true)) AS r ON r.__row = l.leader"
    )
    try:
        cursor = connection.execute(
            insert_query,
            [round_number, round_key, str(lines_path), str(regions_path)],
        )
    except DUCKDB_READ_ERRORS as exc:
        if programming_error(exc):
            raise
        for path, label in ((regions_path, "regions"), (lines_path, "lines")):
            if not path.is_file():
                raise missing(path, label) from None
        raise_read_error(regions_path, exc)
    inserted = int(cursor.rowcount)
    if inserted != expected_lines:
        raise corrupted(regions_path, "does not match its lines")
    return inserted


def load_round_into_results(
    connection, folder: Path, round_number: int, round_key: str
) -> int:
    try:
        return _load_round(connection, Path(folder), int(round_number), round_key)
    except SlabError as exc:
        if exc.code in PREFIXED_CODES:
            details = {"round": int(round_number), "round_key": round_key}
            raise SlabError(
                exc.code,
                f"Round {int(round_number)} ({round_key}): {exc.message}",
                exc.hint,
                file=exc.file,
                details=details,
            ) from None
        raise
    except MEMORY_ERRORS:
        raise query_memory_error(
            f"Round {int(round_number)} ({round_key}): "
            "The results query ran out of memory."
        ) from None
