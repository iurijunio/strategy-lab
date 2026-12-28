import csv
import json
import os
from pathlib import Path

import duckdb
import pytest
from job_support import make_task
from worker_support import wait_for

from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
CSV_COLUMNS = [
    "round",
    "round_key",
    "median_fr",
    "best_fr",
    "parameters",
    "stop",
    "target",
    "window_start",
    "window_end",
    "window_close",
    "weekdays",
    "trades",
    "net",
    "drawdown",
    "members",
    "good_marker",
    "to_scan",
    "reason",
]
TWO_ROUNDS = {"exit_modes": ["no_signal_exit", "opposite_signal"]}
CSV_FIELDS = tuple(CSV_COLUMNS)


def csv_view(line):
    view = {name: line[name] for name in CSV_COLUMNS if name in line}
    view["window"] = line["window"]
    return view


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def minute_text(value):
    value = int(value)
    return f"{value // 60:02d}:{value % 60:02d}"


def weekday_names(mask):
    return [WEEKDAYS[day - 1] for day in range(1, 8) if int(mask) & (1 << (day - 1))]


def expected_lines(project, task_id):
    rounds = list_rounds(project.data_path, task_id)
    folder = project.data_path / get_task(project.data_path, task_id).result_folder
    expected = []
    for row in rounds:
        if row.state != "done":
            continue
        stored = read_round(folder, row.round_key)
        regions = stored.regions
        timeframe, direction, stop_type, target_type, exit_mode = row.round_key.split(
            ":"
        )
        for line_index, line in enumerate(stored.lines):
            leader = line.leader
            parameters = {
                name[len("gene_") :]: float(regions[name][leader])
                if regions[name].dtype.kind == "f"
                else int(regions[name][leader])
                for name in regions
                if name.startswith("gene_")
                and name not in ("gene_stop", "gene_target", "gene_window_start")
            }
            stop_value = regions["gene_stop"][leader]
            target_value = regions["gene_target"][leader]
            expected.append(
                {
                    "id": f"{row.round_number}-{line_index}",
                    "family_id": None,
                    "round": row.round_number,
                    "round_key": row.round_key,
                    "timeframe": timeframe,
                    "direction": direction,
                    "stop_type": stop_type,
                    "target_type": target_type,
                    "exit_mode": exit_mode,
                    "parameters": parameters,
                    "stop": int(stop_value)
                    if float(stop_value).is_integer()
                    and regions["gene_stop"].dtype.kind != "f"
                    else float(stop_value),
                    "target": float(target_value)
                    if regions["gene_target"].dtype.kind == "f"
                    else int(target_value),
                    "window": {
                        "start": minute_text(regions["start"][leader]),
                        "end": minute_text(regions["end"][leader]),
                        "close": minute_text(regions["close"][leader]),
                    },
                    "weekdays": weekday_names(regions["weekday_mask"][leader]),
                    "trades": int(regions["trades"][leader]),
                    "net": float(regions["net"][leader]),
                    "drawdown": float(regions["drawdown"][leader]),
                    "best_fr": float(line.best_fr),
                    "median_fr": float(line.median_fr),
                    "members": int(line.member_count),
                    "good_marker": bool(line.good_marker),
                    "to_scan": bool(line.to_scan),
                    "reason": line.reason,
                    "_order": (row.round_number, line_index),
                }
            )
    expected.sort(key=lambda item: (-item["median_fr"], *item["_order"]))
    for item in expected:
        item.pop("_order")
    _attach_family_ids(project.data_path, task_id, folder, expected)
    return expected


def _attach_family_ids(data_path, task_id, folder, expected):
    from strategy_lab.errors import SlabError
    from strategy_lab.mining.families.family_file import read_family_file
    from strategy_lab.storage.queue.family_joins import list_family_joins

    ready = {
        row.timeframe
        for row in list_family_joins(data_path, task_id)
        if row.state == "ready"
    }
    mapping = {}
    for timeframe in ready:
        try:
            document = read_family_file(folder, timeframe)
        except SlabError:
            continue
        for family in document["families"]:
            for line_id in family["line_ids"]:
                mapping[line_id] = family["id"]
    for item in expected:
        item["family_id"] = mapping.get(item["id"]) if item["to_scan"] else None


def run_small_search(project):
    task = make_task(project)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    return task


def parse_csv(path, header=True):
    with open(path, encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == CSV_COLUMNS
    parsed = []
    for row in rows[1:] if header else rows:
        assert len(row) == len(CSV_COLUMNS)
        item = dict(zip(CSV_COLUMNS, row))
        item["round"] = int(item["round"])
        item["median_fr"] = float(item["median_fr"])
        item["best_fr"] = float(item["best_fr"])
        item["parameters"] = json.loads(item["parameters"])
        item["stop"] = json.loads(item["stop"])
        item["target"] = json.loads(item["target"])
        item["window"] = {
            "start": item.pop("window_start"),
            "end": item.pop("window_end"),
            "close": item.pop("window_close"),
        }
        item["weekdays"] = item["weekdays"].split(";") if item["weekdays"] else []
        item["trades"] = int(item["trades"])
        item["net"] = float(item["net"])
        item["drawdown"] = float(item["drawdown"])
        item["members"] = int(item["members"])
        item["good_marker"] = item["good_marker"] == "true"
        item["to_scan"] = item["to_scan"] == "true"
        item["reason"] = item["reason"] or None
        parsed.append(item)
    return parsed


def rewrite_parquet(path, query, params, metadata_override=None):
    with duckdb.connect(":memory:") as connection:
        rows = connection.execute(
            "SELECT key, value FROM parquet_kv_metadata(?)", [str(path)]
        ).fetchall()
        metadata = {}
        for key, value in rows:
            metadata[key.decode("utf-8") if isinstance(key, bytes) else str(key)] = (
                value.decode("utf-8") if isinstance(value, bytes) else str(value)
            )
        if metadata_override:
            metadata.update(metadata_override)
        parts = []
        for key, value in metadata.items():
            escaped = value.replace("'", "''")
            parts.append(f"'{key}': '{escaped}'")
        temp = path.with_name(path.name + ".new")
        connection.execute(
            f"COPY ({query}) TO ? (FORMAT PARQUET, KV_METADATA {chr(123)}"
            f"{', '.join(parts)}{chr(125)})",
            [*params, str(temp)],
        )
    os.replace(temp, path)
    return metadata
