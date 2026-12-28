from typing import Any

from strategy_lab.cli.text_table import (
    display,
    fit,
    join_lines,
    number,
    pick_columns,
    table,
    terminal_width,
    vertical,
    write_text,
)


RESULT_FIELDS = [
    ("id", "id"),
    ("round", "round"),
    ("timeframe", "timeframe"),
    ("direction", "direction"),
    ("stop_type", "stop_type"),
    ("target_type", "target_type"),
    ("exit_mode", "exit_mode"),
    ("median_fr", "median_fr"),
    ("best_fr", "best_fr"),
    ("stop", "stop"),
    ("target", "target"),
    ("window", "window"),
    ("weekdays", "weekdays"),
    ("trades", "trades"),
    ("net", "net"),
    ("drawdown", "drawdown"),
    ("members", "members"),
    ("good_marker", "good_marker"),
    ("to_scan", "to_scan"),
    ("reason", "reason"),
    ("params", "parameters"),
]
JOB_FIELDS = [
    ("id", "id"),
    ("state", "state"),
    ("rounds", "rounds_done"),
    ("total", "total_rounds"),
    ("current_round", "current_round"),
    ("tests", "current_tests"),
    ("finds", "find_count"),
    ("pending", "pending_request"),
    ("strategy", "strategy"),
    ("instrument", "instrument"),
    ("failure", "failure_code"),
]
JOB_HEADERS = [
    "id",
    "state",
    "rounds",
    "tests",
    "finds",
    "pending",
    "strategy",
    "instrument",
    "failure",
]
JOB_TIERS = [
    (
        110,
        [
            "id",
            "state",
            "rounds",
            "tests",
            "finds",
            "pending",
            "strategy",
            "instrument",
            "failure",
        ],
    ),
    (
        70,
        [
            "id",
            "state",
            "rounds",
            "tests",
            "finds",
            "pending",
            "strategy",
            "instrument",
        ],
    ),
    (42, ["id", "state", "rounds", "tests", "finds", "strategy"]),
]


def _rounds_text(item: dict[str, Any]) -> str:
    total = "-" if item["total_rounds"] is None else item["total_rounds"]
    return f"{item['rounds_done']}/{total}"


def _job_values(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": item["id"],
        "state": item["state"],
        "rounds": _rounds_text(item),
        "tests": display(item["current_tests"]),
        "finds": display(item["find_count"]),
        "pending": display(item["pending_request"]),
        "strategy": item["strategy"],
        "instrument": item["instrument"],
        "failure": display(item["failure_code"]),
    }


def render_results_text(payload: dict[str, Any], width: int) -> str:
    lines = [
        fit(
            f"task {payload['task_id']} {payload['strategy']}/{payload['instrument']}"
            f" rounds {payload['rounds_finished']}/{payload['rounds_total']}"
            f" page {payload['page']}/{payload['total_pages']}"
            f" lines {payload['total_lines']}",
            width,
        )
    ]
    rows = payload["lines"]
    if not rows:
        lines.append(fit("No lines.", width))
        return join_lines(lines, width)
    if width < 46:
        lines.extend(vertical(rows, RESULT_FIELDS, width))
        return join_lines(lines, width)
    headers = [
        "id",
        "round",
        "timeframe",
        "direction",
        "stop_type",
        "target_type",
        "exit_mode",
        "median",
        "best",
        "trades",
        "net",
        "dd",
        "mem",
        "mark",
        "scan",
        "params",
        "reason",
    ]
    tiers = [
        (
            160,
            [
                "id",
                "round",
                "timeframe",
                "direction",
                "stop_type",
                "target_type",
                "exit_mode",
                "median",
                "best",
                "trades",
                "net",
                "dd",
                "mem",
                "mark",
                "scan",
                "params",
                "reason",
            ],
        ),
        (
            110,
            [
                "round",
                "median",
                "best",
                "trades",
                "net",
                "dd",
                "mem",
                "mark",
                "scan",
                "params",
                "reason",
            ],
        ),
        (
            78,
            [
                "round",
                "median",
                "best",
                "trades",
                "net",
                "dd",
                "scan",
                "params",
                "reason",
            ],
        ),
        (46, ["round", "median", "best", "trades", "net", "scan"]),
    ]
    indexes = pick_columns(headers, width, tiers)
    table_rows = []
    for item in rows:
        formatted = {
            "id": item["id"],
            "round": item["round"],
            "timeframe": item["timeframe"],
            "direction": item["direction"],
            "stop_type": item["stop_type"],
            "target_type": item["target_type"],
            "exit_mode": item["exit_mode"],
            "median": number(item["median_fr"]),
            "best": number(item["best_fr"]),
            "trades": item["trades"],
            "net": number(item["net"], 2),
            "dd": number(item["drawdown"], 2),
            "mem": item["members"],
            "mark": display(item["good_marker"]),
            "scan": display(item["to_scan"]),
            "params": display(item["parameters"]),
            "reason": display(item["reason"]),
        }
        table_rows.append([formatted[headers[index]] for index in indexes])
    chosen = [headers[index] for index in indexes]
    lines.extend(table(chosen, table_rows, width))
    return join_lines(lines, width)


def render_jobs_list_text(payload: dict[str, Any], width: int) -> str:
    tasks = payload["tasks"]
    if not tasks:
        return fit("No tasks.", width) + "\n"
    if width < 42:
        return join_lines(vertical(tasks, JOB_FIELDS, width), width)
    indexes = pick_columns(JOB_HEADERS, width, JOB_TIERS)
    rows = []
    for item in tasks:
        values = _job_values(item)
        rows.append([values[JOB_HEADERS[index]] for index in indexes])
    chosen = [JOB_HEADERS[index] for index in indexes]
    return join_lines(table(chosen, rows, width), width)


def render_jobs_show_text(payload: dict[str, Any], width: int) -> str:
    lines: list[str] = []
    if width < 42:
        lines.extend(
            vertical([payload], JOB_FIELDS + [("folder", "result_folder")], width)
        )
    else:
        indexes = pick_columns(JOB_HEADERS, width, JOB_TIERS)
        values = _job_values(payload)
        chosen = [JOB_HEADERS[index] for index in indexes]
        lines.extend(table(chosen, [[values[name] for name in chosen]], width))
    rounds = payload.get("rounds", [])
    if not rounds:
        lines.append(fit("No rounds.", width))
        return join_lines(lines, width)
    lines.append("")
    if width < 42:
        fields = [
            ("round", "round_number"),
            ("state", "state"),
            ("tests", "tests"),
            ("finds", "find_count"),
            ("elapsed", "elapsed_seconds"),
            ("end", "end_reason"),
        ]
        lines.extend(vertical(rounds, fields, width))
    else:
        headers = ["round", "state", "tests", "finds", "elapsed", "end"]
        tiers = [
            (72, headers),
            (42, ["round", "state", "tests", "finds", "end"]),
        ]
        indexes = pick_columns(headers, width, tiers)
        rows = []
        for item in rounds:
            values = {
                "round": item["round_number"],
                "state": item["state"],
                "tests": display(item["tests"]),
                "finds": display(item["find_count"]),
                "elapsed": number(item["elapsed_seconds"], 2),
                "end": display(item["end_reason"]),
            }
            rows.append([values[headers[index]] for index in indexes])
        chosen = [headers[index] for index in indexes]
        lines.extend(table(chosen, rows, width))
    return join_lines(lines, width)
