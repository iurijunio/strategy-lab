from fractions import Fraction
import math

import numpy as np
from numba import njit

from strategy_lab.mining.files.line_ids import parse_line_id
from strategy_lab.mining.files.results_options import WEEKDAYS

DIRECTION_ORDER = ("long", "short", "both")
STOP_TYPE_ORDER = ("points", "percent")
TARGET_TYPE_ORDER = ("stop_multiple",)
EXIT_MODE_ORDER = ("opposite_signal", "no_signal_exit", "reverse")


def limit_fraction(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Fraction)):
        raise ValueError("min_equal_trades must be a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("min_equal_trades must be finite")
    fraction = value if isinstance(value, Fraction) else Fraction(str(value))
    if not 0 < fraction <= 1:
        raise ValueError("min_equal_trades must be above 0 and at most 1")
    return fraction.numerator, fraction.denominator


def _order_key(line):
    parsed = parse_line_id(line.get("id"))
    if parsed is None:
        raise ValueError(f"invalid line id: {line.get('id')!r}")
    round_number, line_index = parsed
    if round_number != int(line["round"]):
        raise ValueError(f"line id {line['id']} does not match its round")
    return -float(line["median_fr"]), round_number, line_index


def _normalize_keys(raw):
    keys = np.asarray(raw)
    if keys.ndim != 1 or keys.dtype.kind not in "iu":
        raise ValueError("trade keys must be a one-dimensional integer array")
    if keys.size and int(keys.min()) < 0:
        raise ValueError("trade keys must not be negative")
    if (
        keys.dtype.kind == "u"
        and keys.size
        and int(keys.max()) > np.iinfo(np.int64).max
    ):
        raise ValueError("trade keys are too large")
    return np.unique(keys).astype(np.int64, copy=False)


def _prefix(keys, rank, numerator, denominator):
    size = int(keys.size)
    if size == 0:
        return keys
    threshold = (numerator * size + denominator - 1) // denominator
    length = size - threshold + 1
    if length >= size:
        return keys
    positions = np.argpartition(rank[keys], length - 1)[:length]
    return keys[positions]


@njit(nogil=True)
def _overlap_kernel(left, right):
    i = 0
    j = 0
    equal = 0
    n = left.shape[0]
    m = right.shape[0]
    while i < n and j < m:
        a = left[i]
        b = right[j]
        if a == b:
            equal += 1
            i += 1
            j += 1
        elif a < b:
            i += 1
        else:
            j += 1
    return equal


def _overlap(left, right):
    if left.size == 0 or right.size == 0:
        return 0
    return int(_overlap_kernel(left, right))


def _matches(left, right, numerator, denominator):
    equal = _overlap(left, right)
    union = int(left.size) + int(right.size) - equal
    return equal * denominator >= union * numerator


def _ordered(present, order):
    extras = sorted(set(present) - set(order))
    return [item for item in order if item in present] + extras


def _median(values):
    ordered = sorted(values)
    size = len(ordered)
    middle = size // 2
    if size % 2:
        return float(ordered[middle])
    return float((ordered[middle - 1] + ordered[middle]) / 2.0)


def _parameter_names(members):
    names = list(members[0]["parameters"])
    known = set(names)
    extras = sorted(
        {
            name
            for member in members
            for name in member["parameters"]
            if name not in known
        }
    )
    return names + extras


def _parameter_ranges(members):
    ranges = {}
    for name in _parameter_names(members):
        values = [member["parameters"][name] for member in members]
        ranges[name] = {"min": min(values), "max": max(values)}
    return ranges


def _stop_ranges(members):
    present = {member["stop_type"] for member in members}
    ranges = {}
    for stop_type in _ordered(present, STOP_TYPE_ORDER):
        values = [
            member["stop"] for member in members if member["stop_type"] == stop_type
        ]
        ranges[stop_type] = {"min": min(values), "max": max(values)}
    return ranges


def _windows(members):
    unique = {}
    for member in members:
        window = member["window"]
        key = (window["start"], window["end"], window["close"])
        unique[key] = {
            "start": key[0],
            "end": key[1],
            "close": key[2],
        }
    return [unique[key] for key in sorted(unique)]


def _weekday_groups(members):
    unique = set()
    for member in members:
        days = []
        for name in member["weekdays"]:
            if name not in WEEKDAYS:
                raise ValueError(f"invalid weekday: {name!r}")
            if name not in days:
                days.append(name)
        if not days:
            raise ValueError("a line must have at least one weekday")
        unique.add(tuple(day for day in WEEKDAYS if day in set(days)))
    ordered = sorted(unique, key=lambda group: tuple(WEEKDAYS.index(d) for d in group))
    return [list(group) for group in ordered]


def _family_payload(timeframe, index, members):
    best_values = [float(member["best_fr"]) for member in members]
    targets = [member["target"] for member in members]
    line_ids = [member["id"] for member in members]
    return {
        "id": f"{timeframe}-{index}",
        "timeframe": timeframe,
        "rounds": sorted({int(member["round"]) for member in members}),
        "directions": _ordered(
            {member["direction"] for member in members}, DIRECTION_ORDER
        ),
        "stop_types": _ordered(
            {member["stop_type"] for member in members}, STOP_TYPE_ORDER
        ),
        "target_types": _ordered(
            {member["target_type"] for member in members}, TARGET_TYPE_ORDER
        ),
        "exit_modes": _ordered(
            {member["exit_mode"] for member in members}, EXIT_MODE_ORDER
        ),
        "lines": len(members),
        "best_fr": max(best_values),
        "median_fr": _median(best_values),
        "ranges_to_test": {
            "parameters": _parameter_ranges(members),
            "stop": _stop_ranges(members),
            "target": {"min": min(targets), "max": max(targets)},
        },
        "windows": _windows(members),
        "weekday_groups": _weekday_groups(members),
        "cover_line_id": line_ids[0],
        "line_ids": line_ids,
    }


def form_families(timeframe, lines, keys_by_id, min_equal_trades, stop_check=None):
    numerator, denominator = limit_fraction(min_equal_trades)
    ordered = sorted(lines, key=_order_key)
    if not ordered:
        return []
    keys = {}
    max_key = -1
    for line in ordered:
        line_id = line["id"]
        array = _normalize_keys(keys_by_id[line_id])
        keys[line_id] = array
        if array.size and int(array[-1]) > max_key:
            max_key = int(array[-1])
    if max_key >= 0:
        counts = np.zeros(max_key + 1, dtype=np.int32)
        for array in keys.values():
            np.add.at(counts, array, 1)
        permutation = np.argsort(counts, kind="stable")
        rank = np.empty(max_key + 1, dtype=np.int64)
        rank[permutation] = np.arange(max_key + 1, dtype=np.int64)
        del counts, permutation
    else:
        rank = np.empty(0, dtype=np.int64)
    index = {}
    covers = []
    groups = []
    for line in ordered:
        if stop_check is not None:
            stop_check()
        array = keys.pop(line["id"])
        tokens = _prefix(array, rank, numerator, denominator)
        candidates = set()
        for token in tokens.tolist():
            found = index.get(token)
            if found is not None:
                candidates.update(found)
        matched = None
        for cover_index in sorted(candidates):
            if _matches(array, covers[cover_index], numerator, denominator):
                matched = cover_index
                break
        if matched is None:
            matched = len(groups)
            groups.append([line])
            covers.append(array)
            for token in tokens.tolist():
                index.setdefault(token, []).append(matched)
        else:
            groups[matched].append(line)
    return [
        _family_payload(timeframe, family_index, members)
        for family_index, members in enumerate(groups)
    ]
