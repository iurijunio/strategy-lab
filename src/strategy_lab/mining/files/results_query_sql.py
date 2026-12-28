import re
from typing import Any

from strategy_lab.mining.files.results_options import (
    PARAMETER_PREFIX,
    LineQuery,
    usage_error,
)

SORT_SQL = {
    "round": "round_number",
    "timeframe": "CAST(substring(split_part(round_key, ':', 1), 2) AS BIGINT)",
    "direction": "split_part(round_key, ':', 2)",
    "stop_type": "split_part(round_key, ':', 3)",
    "exit_mode": "split_part(round_key, ':', 5)",
    "target": "CAST(target_text AS DOUBLE)",
    "window.start": "start_minute",
    "window.end": "end_minute",
    "trades": "trades",
    "net": "net",
    "drawdown": "drawdown",
    "best_fr": "best_fr",
    "median_fr": "median_fr",
    "members": "members",
}
WEEKDAY_SORT_SQL = (
    "("
    + " + ".join(
        f"CASE WHEN (weekday_mask & {1 << day}) <> 0 THEN {1 << (6 - day)} ELSE 0 END"
        for day in range(7)
    )
    + ")"
)
_PARAMETER_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _where_parts(
    options: LineQuery | None,
    sweep_only: bool,
    line_keys: Any = None,
) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if options is not None:
        if options.round_number is not None:
            clauses.append("round_number = ?")
            params.append(options.round_number)
        if options.timeframes:
            marks = ", ".join("?" for _ in options.timeframes)
            clauses.append(f"split_part(round_key, ':', 1) IN ({marks})")
            params.extend(options.timeframes)
        if options.direction is not None:
            clauses.append("split_part(round_key, ':', 2) = ?")
            params.append(options.direction)
        if options.weekday_mask is not None:
            clauses.append("(weekday_mask & ?) = ?")
            params.extend((options.weekday_mask, options.weekday_mask))
        if options.start_from is not None:
            clauses.append("start_minute >= ?")
            params.append(options.start_from)
        if options.end_until is not None:
            clauses.append("end_minute <= ?")
            params.append(options.end_until)
        if options.min_fr is not None:
            clauses.append("best_fr >= ?")
            params.append(options.min_fr)
        if options.min_trades is not None:
            clauses.append("trades >= ?")
            params.append(options.min_trades)
        if options.min_net is not None:
            clauses.append("net >= ?")
            params.append(options.min_net)
    if sweep_only or (options is not None and options.sweep):
        clauses.append("to_scan = true")
    if line_keys is not None:
        clauses.append(
            "(round_number, line_index) IN "
            "(SELECT unnest(?::BIGINT[]), unnest(?::BIGINT[]))"
        )
        params.append([int(round_number) for round_number, _ in line_keys])
        params.append([int(line_index) for _, line_index in line_keys])
    return clauses, params


def where_clause(
    options: LineQuery | None = None,
    *,
    sweep_only: bool = False,
    line_keys: Any = None,
) -> tuple[str, list[Any]]:
    clauses, params = _where_parts(options, sweep_only, line_keys)
    if not clauses:
        return "", params
    return " WHERE " + " AND ".join(clauses), params


def _sort_expressions(sort: str) -> tuple[list[str], list[Any]]:
    if sort.startswith(PARAMETER_PREFIX):
        parameter = sort[len(PARAMETER_PREFIX) :]
        if _PARAMETER_NAME.fullmatch(parameter) is None:
            raise usage_error(
                "sort", f"Unknown sort column '{sort}' in parameter 'sort'."
            )
        return (
            ["CAST(json_extract_string(parameters_json, ?) AS DOUBLE)"],
            ["$." + parameter],
        )
    if sort == "stop":
        return (
            [
                "CASE WHEN split_part(round_key, ':', 3) = 'points' THEN 0 ELSE 1 END",
                "CAST(stop_text AS DOUBLE)",
            ],
            [],
        )
    if sort == "weekdays":
        return [WEEKDAY_SORT_SQL], []
    if sort in SORT_SQL:
        return [SORT_SQL[sort]], []
    raise usage_error("sort", f"Unknown sort column '{sort}' in parameter 'sort'.")


def order_clause(options: LineQuery | None = None) -> tuple[str, list[Any]]:
    query = options or LineQuery()
    direction = "DESC" if query.order == "desc" else "ASC"
    expressions, params = _sort_expressions(query.sort)
    parts = [f"{expression} {direction} NULLS LAST" for expression in expressions]
    parts.extend(("round_number ASC", "line_index ASC"))
    return " ORDER BY " + ", ".join(parts), params
