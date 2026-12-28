from strategy_lab.mining.families.family_file import FAMILY_FORMAT_VERSION

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return float((ordered[middle - 1] + ordered[middle]) / 2.0)


def _ordered(present, order):
    extras = sorted(set(present) - set(order))
    return [item for item in order if item in present] + extras


def _range(values):
    return {"min": min(values), "max": max(values)}


def _ranges(members):
    known = list(members[0]["parameters"])
    extras = sorted(
        {
            name
            for member in members
            for name in member["parameters"]
            if name not in set(known)
        }
    )
    stop_types = _ordered(
        {member["stop_type"] for member in members},
        ("points", "percent"),
    )
    return {
        "parameters": {
            name: _range([member["parameters"][name] for member in members])
            for name in known + extras
        },
        "stop": {
            stop_type: _range(
                [
                    member["stop"]
                    for member in members
                    if member["stop_type"] == stop_type
                ]
            )
            for stop_type in stop_types
        },
        "target": _range([member["target"] for member in members]),
    }, stop_types


def _windows(members):
    unique = sorted(
        {
            (
                member["window"]["start"],
                member["window"]["end"],
                member["window"]["close"],
            )
            for member in members
        }
    )
    return [
        {"start": start, "end": end, "close": close} for start, end, close in unique
    ]


def _weekday_groups(members):
    present = {
        tuple(day for day in WEEKDAYS if day in set(member["weekdays"]))
        for member in members
    }
    ordered = sorted(
        present,
        key=lambda group: tuple(WEEKDAYS.index(day) for day in group),
    )
    return [list(group) for group in ordered]


def _family(timeframe, index, line_ids, members):
    ranges, stop_types = _ranges(members)
    best_values = [float(member["best_fr"]) for member in members]
    return {
        "id": f"{timeframe}-{index}",
        "timeframe": timeframe,
        "rounds": sorted({int(member["round"]) for member in members}),
        "directions": _ordered(
            {member["direction"] for member in members},
            ("long", "short", "both"),
        ),
        "stop_types": stop_types,
        "target_types": _ordered(
            {member["target_type"] for member in members},
            ("stop_multiple",),
        ),
        "exit_modes": _ordered(
            {member["exit_mode"] for member in members},
            ("opposite_signal", "no_signal_exit", "reverse"),
        ),
        "lines": len(members),
        "best_fr": max(best_values),
        "median_fr": _median(best_values),
        "ranges_to_test": ranges,
        "windows": _windows(members),
        "weekday_groups": _weekday_groups(members),
        "cover_line_id": line_ids[0],
        "line_ids": list(line_ids),
    }


def build_family_document(timeframe, groups, lines_by_id):
    families = [
        _family(
            timeframe,
            index,
            line_ids,
            [lines_by_id[line_id] for line_id in line_ids],
        )
        for index, line_ids in enumerate(groups)
    ]
    return {
        "schema_version": FAMILY_FORMAT_VERSION,
        "timeframe": timeframe,
        "min_equal_trades": 0.7,
        "line_count": sum(len(group) for group in groups),
        "families": families,
    }
