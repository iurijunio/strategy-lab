import json
from pathlib import Path
from typing import Any

import numpy as np

from strategy_lab.mining.files.round_decode import corrupted
from strategy_lab.mining.files.round_files import (
    TRADES_MAX,
    WEEKDAY_MASK_MAX,
    sql_identifier,
)

RESERVED_GENES = ("stop", "target", "window_start")

def _sql_text(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _case_text(column: str, values: list[Any]) -> str:
    branches = " ".join(
        f"WHEN {index} THEN {_sql_text(json.dumps(value, ensure_ascii=False))}"
        for index, value in enumerate(values)
    )
    return f"CASE {column} {branches} END"


def _parameters_expression(genes: list[tuple[str, np.ndarray]]) -> str:
    params = [(name, table) for name, table in genes if name not in RESERVED_GENES]
    if not params:
        return _sql_text("{}")
    pieces: list[str] = []
    for index, (name, table) in enumerate(params):
        prefix = "{" if index == 0 else ","
        pieces.append(_sql_text(prefix + json.dumps(name, ensure_ascii=False) + ":"))
        pieces.append(_case_text(sql_identifier(f"position_{name}"), table.tolist()))
    pieces.append(_sql_text("}"))
    return " || ".join(pieces)


def _gene_expression(genes: list[tuple[str, np.ndarray]], name: str, path: Path) -> str:
    for gene_name, table in genes:
        if gene_name == name:
            return _case_text(sql_identifier(f"position_{name}"), table.tolist())
    raise corrupted(path, f"has no '{name}' gene metadata")


def _line_query() -> str:
    return (
        "SELECT line_index, leader, median_fr, best_fr, member_count, good_marker, "
        "to_scan, reason FROM read_parquet(?, file_row_number=true) "
        "WHERE member_index = leader"
    )


def _region_select(genes: list[tuple[str, np.ndarray]]) -> str:
    names = [
        "start",
        "end",
        "close",
        "weekday_mask",
        "net",
        "drawdown",
        *(f"weekday_trades_{day}" for day in range(1, 8)),
        *(f"weekday_net_{day}" for day in range(1, 8)),
    ]
    columns = ["file_row_number AS __row"]
    columns.extend(sql_identifier(name) for name in names)
    columns.extend(sql_identifier(f"position_{name}") for name, _ in genes)
    return ", ".join(columns)


def _invalid_predicate(genes: list[tuple[str, np.ndarray]]) -> str:
    needed = [
        "start",
        "end",
        "close",
        "weekday_mask",
        "net",
        "drawdown",
        *(f"weekday_trades_{day}" for day in range(1, 8)),
        *(f"weekday_net_{day}" for day in range(1, 8)),
    ]
    groups = [f"r.{sql_identifier(name)} IS NULL" for name in needed]
    for name, _ in genes:
        groups.append(f"r.{sql_identifier(f'position_{name}')} IS NULL")
    groups.append(
        'r."start" < 0 OR r."start" > 1440 OR r."end" < 0 '
        'OR r."end" > 1440 OR r."close" < 0 OR r."close" > 1440 '
        'OR r."start" > r."end" OR r."end" > r."close"'
    )
    mask = sql_identifier("weekday_mask")
    groups.append(f"r.{mask} < 0 OR r.{mask} > {WEEKDAY_MASK_MAX}")
    net = sql_identifier("net")
    drawdown = sql_identifier("drawdown")
    groups.append(
        f"NOT isfinite(r.{net}) OR NOT isfinite(r.{drawdown}) OR r.{drawdown} <= 0"
    )
    quotient = f"(r.{net} / r.{drawdown})"
    groups.append(
        f"r.{drawdown} > 0 AND ({quotient} IS NULL OR NOT isfinite({quotient}))"
    )
    for day in range(1, 8):
        column = sql_identifier(f"weekday_trades_{day}")
        groups.append(f"r.{column} < 0 OR r.{column} > {TRADES_MAX}")
        weekday_net = sql_identifier(f"weekday_net_{day}")
        groups.append(f"NOT isfinite(r.{weekday_net})")
    for name, table in genes:
        column = sql_identifier(f"position_{name}")
        groups.append(f"r.{column} < 0 OR r.{column} >= {len(table)}")
    return " OR ".join(f"({group})" for group in groups)


def _trades_expression() -> str:
    mask = sql_identifier("weekday_mask")
    parts = [
        f"CASE WHEN (r.{mask} & {1 << (day - 1)}) <> 0 "
        f"THEN r.{sql_identifier(f'weekday_trades_{day}')} ELSE 0 END"
        for day in range(1, 8)
    ]
    return "(" + " + ".join(parts) + ")"

