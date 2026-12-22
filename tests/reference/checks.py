import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from trading_core.candles.duckdb_session import memory_connection

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "tests" / "reference"
INDEX_PATH = REFERENCE / "index.json"
TRADES_PATH = REFERENCE / "trades.parquet"
TIMEFRAMES = {"M1", "M2", "M5", "M7", "M15", "M30", "M60"}
TARGETS = [round(0.5 * i, 1) for i in range(1, 13)]
TOLERANCE = 0.000001


@lru_cache(maxsize=1)
def load_reference():
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    with memory_connection() as con:
        cursor = con.execute("SELECT * FROM read_parquet(?)", [str(TRADES_PATH)])
        names = [item[0] for item in cursor.description]
        rows = [dict(zip(names, row)) for row in cursor.fetchall()]
    return index, rows


def check_signature(index, actual_signature, count, first_ts, last_ts):
    errors = []
    candles = index.get("candles", {})
    if candles.get("signature") != actual_signature:
        errors.append("candle signature differs")
    if candles.get("count") != count:
        errors.append("candle count differs")
    if candles.get("first_ts") != first_ts or candles.get("last_ts") != last_ts:
        errors.append("candle bounds differ")
    return errors


def check_period(index, trades):
    errors = []
    period = index.get("period", {})
    if period != {"start_date": "2021-03-16", "end_date": "2025-12-31"}:
        errors.append("index period differs")
    start = datetime(2021, 3, 16)
    end = datetime(2026, 1, 1)
    for row in trades:
        entry, exit_ = row["entry_ts"], row["exit_ts"]
        if not isinstance(entry, datetime) or not start <= entry < end:
            errors.append(f"entry outside period: {row['case_id']} {entry}")
        if not isinstance(exit_, datetime) or not start <= exit_ < end:
            errors.append(f"exit outside period: {row['case_id']} {exit_}")
        if (
            isinstance(entry, datetime)
            and isinstance(exit_, datetime)
            and entry > exit_
        ):
            errors.append(f"entry after exit: {row['case_id']} {entry} {exit_}")
    return errors


def check_cases(index, trades):
    errors = []
    cases = index.get("cases", [])
    ids = [case.get("case_id") for case in cases]
    if len(ids) != len(set(ids)) or any(not item for item in ids):
        errors.append("case ids are not unique")
    by_id = {case["case_id"]: case for case in cases}
    grouped = {}
    for row in trades:
        case_id = row["case_id"]
        if case_id not in by_id:
            errors.append(f"unknown case id in trades: {case_id}")
            continue
        grouped.setdefault(case_id, []).append(row)
    declared_total = 0
    for case_id, case in by_id.items():
        rows = grouped.get(case_id, [])
        declared_total += case["trade_count"]
        if case["trade_count"] != len(rows):
            errors.append(f"trade count differs for {case_id}")
        for key in ("gross", "costs", "net"):
            total = sum(row[key] for row in rows)
            if abs(case[f"{key}_sum"] - total) > TOLERANCE:
                errors.append(f"{key} sum differs for {case_id}")
    if declared_total != len(trades):
        errors.append("sum of declared counts differs from trade rows")
    summary = index.get("summary", {})
    if summary:
        if summary.get("case_count") != len(cases):
            errors.append("summary case_count differs")
        if summary.get("trade_count") != len(trades):
            errors.append("summary trade_count differs")
        if summary.get("ambiguous_total") != sum(c["ambiguous_total"] for c in cases):
            errors.append("summary ambiguous_total differs")
        for key in ("gross", "costs", "net"):
            total = sum(row[key] for row in trades)
            if abs(summary[f"{key}_sum"] - total) > TOLERANCE:
                errors.append(f"summary {key} differs")
        counts = {reason: 0 for reason in ("stop", "target", "signal", "close_time")}
        for row in trades:
            if row["exit_reason"] in counts:
                counts[row["exit_reason"]] += 1
        for reason, total in counts.items():
            if summary.get(f"{reason}_exits") != total:
                errors.append(f"summary {reason}_exits differs")
        flips = 0
        for case_id, case in by_id.items():
            if case["exit_mode"] != "reverse":
                continue
            rows = sorted(grouped.get(case_id, []), key=lambda row: row["group_id"])
            for left, right in zip(rows, rows[1:]):
                if (
                    left["exit_reason"] == "signal"
                    and left["exit_ts"] == right["entry_ts"]
                    and left["side"] != right["side"]
                ):
                    flips += 1
        if summary.get("reversal_flips") != flips:
            errors.append("summary reversal_flips differs")
    return errors


def check_coverage(index):
    errors = []
    cases = index.get("cases", [])
    if index.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    if not cases:
        return ["no cases"]
    if {c["timeframe"] for c in cases} != TIMEFRAMES:
        errors.append("missing timeframe coverage")
    if {c["direction"] for c in cases} != {"long", "short", "both"}:
        errors.append("missing direction coverage")
    if {c["exit_mode"] for c in cases} != {
        "opposite_signal",
        "no_signal_exit",
        "reverse",
    }:
        errors.append("missing exit mode coverage")
    for case in cases:
        cid = case["case_id"]
        if case["exit_mode"] not in {"opposite_signal", "no_signal_exit", "reverse"}:
            errors.append(f"invalid exit mode {cid}")
        if case["exit_mode"] == "reverse" and case["direction"] != "both":
            errors.append(f"reverse without both directions {cid}")
        if case["direction"] not in {"long", "short", "both"}:
            errors.append(f"invalid direction {cid}")
        if not 3 <= case["channel_period"] <= 400:
            errors.append(f"channel_period out of range {cid}")
        if not 0 <= case["offset_ticks"] <= 40:
            errors.append(f"offset_ticks out of range {cid}")
        if not 0 <= case["min_width_points"] <= 3000:
            errors.append(f"min_width_points out of range {cid}")
        points, percent = case["stop_points"], case["stop_percent"]
        if points is not None and percent is not None:
            errors.append(f"both stop points and percent {cid}")
        if points is not None and (
            not isinstance(points, int) or points <= 0 or points % 5
        ):
            errors.append(f"invalid stop_points {cid}")
        if percent is not None and (
            not isinstance(percent, (int, float)) or percent <= 0
        ):
            errors.append(f"invalid stop_percent {cid}")
        target = case["target_multiple"]
        if target is not None:
            if points is None and percent is None:
                errors.append(f"target without stop {cid}")
            if not (
                0.5 <= target <= 6 and abs(target * 2 - round(target * 2)) < TOLERANCE
            ):
                errors.append(f"invalid target_multiple {cid}")
        for key in ("entry_start", "entry_end", "close_time"):
            value = case[key]
            if not isinstance(value, int) or not 0 <= value <= 1439:
                errors.append(f"invalid {key} {cid}")
        if not case["entry_start"] <= case["entry_end"] <= case["close_time"]:
            errors.append(f"invalid time window {cid}")
        days = case["weekdays"]
        if (
            not isinstance(days, list)
            or not days
            or days != sorted(set(days))
            or any(not isinstance(day, int) or not 1 <= day <= 7 for day in days)
        ):
            errors.append(f"invalid weekdays {cid}")
        if case["contracts"] != 1 or case["slippage_ticks"] != 1:
            errors.append(f"invalid contracts or slippage {cid}")
        if not isinstance(case["ambiguous_total"], int) or case["ambiguous_total"] < 0:
            errors.append(f"invalid ambiguous_total {cid}")
    if not any(c["stop_points"] is None and c["stop_percent"] is None for c in cases):
        errors.append("missing no stop case")
    if not any(c["stop_points"] is not None for c in cases):
        errors.append("missing stop points case")
    if not any(c["stop_percent"] is not None for c in cases):
        errors.append("missing stop percent case")
    if not any(c["target_multiple"] is None for c in cases):
        errors.append("missing no target case")
    if {c["target_multiple"] for c in cases if c["target_multiple"] is not None} != set(
        TARGETS
    ):
        errors.append("missing target multiple coverage")
    channels = {c["channel_period"] for c in cases}
    offsets = {c["offset_ticks"] for c in cases}
    widths = {c["min_width_points"] for c in cases}
    if not {3, 400} <= channels or not any(3 < value < 400 for value in channels):
        errors.append("missing channel_period coverage")
    if not {0, 40} <= offsets or not any(0 < value < 40 for value in offsets):
        errors.append("missing offset_ticks coverage")
    if not {0, 3000} <= widths or not any(0 < value < 3000 for value in widths):
        errors.append("missing min_width_points coverage")
    if (
        len({c["entry_start"] for c in cases}) < 2
        or len({c["entry_end"] for c in cases}) < 2
    ):
        errors.append("missing entry window coverage")
    if len({c["close_time"] for c in cases}) < 2:
        errors.append("missing close time coverage")
    day_sets = {tuple(c["weekdays"]) for c in cases}
    if (
        len(day_sets) < 2
        or (1, 2, 3, 4, 5) not in day_sets
        or not any(set(days) < {1, 2, 3, 4, 5} for days in day_sets)
    ):
        errors.append("missing weekday coverage")
    summary = index.get("summary", {})
    for key in (
        "ambiguous_total",
        "gap_exits",
        "reversal_flips",
        "stop_exits",
        "target_exits",
        "signal_exits",
        "close_time_exits",
    ):
        if not isinstance(summary.get(key), int) or summary[key] <= 0:
            errors.append(f"missing {key} trades")
    instrument = index.get("instrument", {})
    for key in (
        "price_scale",
        "tick_size",
        "point_value",
        "brokerage",
        "fees",
        "slippage_ticks",
    ):
        if key not in instrument:
            errors.append(f"missing instrument {key}")
    copy_sig = index.get("copy_signature", "")
    if len(copy_sig) != 64 or any(ch not in "0123456789abcdef" for ch in copy_sig):
        errors.append("invalid copy_signature")
    libraries = index.get("libraries", {})
    for key in ("python", "numba", "numpy", "pyarrow", "duckdb"):
        if not isinstance(libraries.get(key), str) or not libraries[key]:
            errors.append(f"missing library version {key}")
    return errors
