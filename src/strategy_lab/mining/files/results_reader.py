from collections.abc import Iterator
from contextlib import contextmanager
import json
from typing import Any

from strategy_lab.mining.files.line_ids import format_line_id
from strategy_lab.mining.files.results_options import WEEKDAYS, LineQuery
from strategy_lab.mining.files.results_query_sql import order_clause, where_clause
from strategy_lab.mining.files.results_sql import (
    CREATE_TABLE_SQL,
    DUCKDB_MEMORY_LIMIT,
    load_round_into_results,
)
from strategy_lab.mining.files.round_files import parse_round_key
from trading_core.candles.duckdb_session import memory_connection

RESULT_COLUMNS = (
    "round_number",
    "round_key",
    "line_index",
    "median_fr",
    "best_fr",
    "parameters_json",
    "stop_text",
    "target_text",
    "start_minute",
    "end_minute",
    "close_minute",
    "weekday_mask",
    "trades",
    "net",
    "drawdown",
    "members",
    "good_marker",
    "to_scan",
    "reason",
)
RESULT_SELECT = ", ".join(RESULT_COLUMNS)


def configure_results_connection(
    connection, *, memory_limit: str = DUCKDB_MEMORY_LIMIT
):
    connection.execute("SET threads = 1")
    connection.execute("SET preserve_insertion_order = true")
    connection.execute(f"SET memory_limit = '{memory_limit}'")
    connection.execute(CREATE_TABLE_SQL)
    return connection


@contextmanager
def open_results_connection():
    with memory_connection() as connection:
        yield configure_results_connection(connection)


def _minute_text(value: Any) -> str:
    minutes = int(value)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _row_to_line(row) -> dict[str, Any]:
    (
        round_number,
        round_key,
        line_index,
        median_fr,
        best_fr,
        parameters_json,
        stop_text,
        target_text,
        start_minute,
        end_minute,
        close_minute,
        weekday_mask,
        trades,
        net,
        drawdown,
        members,
        good_marker,
        to_scan,
        reason,
    ) = row[: len(RESULT_COLUMNS)]
    mask = int(weekday_mask)
    timeframe, direction, stop_type, target_type, exit_mode = parse_round_key(
        str(round_key)
    )
    return {
        "id": format_line_id(int(round_number), int(line_index)),
        "family_id": None,
        "round": int(round_number),
        "round_key": str(round_key),
        "timeframe": timeframe,
        "direction": direction,
        "stop_type": stop_type,
        "target_type": target_type,
        "exit_mode": exit_mode,
        "parameters": json.loads(parameters_json),
        "stop": json.loads(stop_text),
        "target": json.loads(target_text),
        "window": {
            "start": _minute_text(start_minute),
            "end": _minute_text(end_minute),
            "close": _minute_text(close_minute),
        },
        "weekdays": [
            WEEKDAYS[day - 1] for day in range(1, 8) if mask & (1 << (day - 1))
        ],
        "trades": int(trades),
        "net": float(net),
        "drawdown": float(drawdown),
        "best_fr": float(best_fr),
        "median_fr": float(median_fr),
        "members": int(members),
        "good_marker": bool(good_marker),
        "to_scan": bool(to_scan),
        "reason": None if reason is None else str(reason),
    }


def count_results(
    connection,
    *,
    options: LineQuery | None = None,
    sweep_only: bool = False,
    line_keys=None,
) -> int:
    where, params = where_clause(
        options,
        sweep_only=sweep_only,
        line_keys=line_keys,
    )
    return int(
        connection.execute(f"SELECT COUNT(*) FROM results{where}", params).fetchone()[0]
    )


def fetch_results_page(
    connection,
    *,
    options: LineQuery | None = None,
    sweep_only: bool = False,
    line_keys=None,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, Any]]:
    where, params = where_clause(
        options,
        sweep_only=sweep_only,
        line_keys=line_keys,
    )
    order, order_params = order_clause(options)
    query = f"SELECT {RESULT_SELECT} FROM results{where}{order} LIMIT ? OFFSET ?"
    rows = connection.execute(
        query, [*params, *order_params, int(limit), int(offset)]
    ).fetchall()
    return [_row_to_line(row) for row in rows]


def iter_results(
    connection,
    *,
    options: LineQuery | None = None,
    sweep_only: bool = False,
) -> Iterator[dict[str, Any]]:
    where, params = where_clause(options, sweep_only=sweep_only)
    order, order_params = order_clause(options)
    result = connection.execute(
        f"SELECT {RESULT_SELECT} FROM results{where}{order}",
        [*params, *order_params],
    )
    while True:
        batch = result.fetchmany(1000)
        if not batch:
            break
        for row in batch:
            yield _row_to_line(row)


__all__ = [
    "configure_results_connection",
    "count_results",
    "fetch_results_page",
    "iter_results",
    "load_round_into_results",
    "open_results_connection",
]
