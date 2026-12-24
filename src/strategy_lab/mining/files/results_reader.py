from collections.abc import Iterator
from contextlib import contextmanager
import json
from typing import Any

from strategy_lab.mining.files.results_sql import (
    CREATE_TABLE_SQL,
    DUCKDB_MEMORY_LIMIT,
    load_round_into_results,
)
from trading_core.candles.duckdb_session import memory_connection

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
RESULT_COLUMNS = (
    "round_number",
    "round_key",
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
RESULT_SELECT = (
    "round_number, round_key, median_fr, best_fr, parameters_json, stop_text, "
    "target_text, start_minute, end_minute, close_minute, weekday_mask, trades, "
    "net, drawdown, members, good_marker, to_scan, reason, line_index"
)


@contextmanager
def open_results_connection():
    with memory_connection() as connection:
        connection.execute("SET threads = 1")
        connection.execute("SET preserve_insertion_order = true")
        connection.execute(f"SET memory_limit = '{DUCKDB_MEMORY_LIMIT}'")
        connection.execute(CREATE_TABLE_SQL)
        yield connection


def _minute_text(value: Any) -> str:
    minutes = int(value)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _row_to_line(row) -> dict[str, Any]:
    values = row[: len(RESULT_COLUMNS)]
    (
        round_number,
        round_key,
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
    ) = values
    mask = int(weekday_mask)
    return {
        "round": int(round_number),
        "round_key": str(round_key),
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


def count_results(connection, *, sweep_only: bool = False) -> int:
    where = " WHERE to_scan = true" if sweep_only else ""
    return int(connection.execute(f"SELECT COUNT(*) FROM results{where}").fetchone()[0])


def _ordered_sql(sweep_only: bool, *, limit: bool) -> str:
    where = " WHERE to_scan = true" if sweep_only else ""
    suffix = " LIMIT ? OFFSET ?" if limit else ""
    return (
        f"SELECT {RESULT_SELECT} FROM results{where} "
        f"ORDER BY median_fr DESC, round_number ASC, line_index ASC{suffix}"
    )


def fetch_results_page(
    connection,
    *,
    sweep_only: bool = False,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, Any]]:
    rows = connection.execute(
        _ordered_sql(sweep_only, limit=True), [int(limit), int(offset)]
    ).fetchall()
    return [_row_to_line(row) for row in rows]


def iter_results(connection, *, sweep_only: bool = False) -> Iterator[dict[str, Any]]:
    result = connection.execute(_ordered_sql(sweep_only, limit=False))
    while True:
        batch = result.fetchmany(1000)
        if not batch:
            break
        for row in batch:
            yield _row_to_line(row)


__all__ = [
    "count_results",
    "fetch_results_page",
    "iter_results",
    "load_round_into_results",
    "open_results_connection",
]
