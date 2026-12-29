from fractions import Fraction
import random

import numpy as np
import pytest

from strategy_lab.mining.families.grouping import form_families


def make_line(
    round_number,
    index,
    median_fr,
    *,
    direction="long",
    stop_type="points",
    stop=100,
    target=1.5,
    parameters=None,
    window=("09:00", "10:00", "10:00"),
    weekdays=("mon",),
    exit_mode="no_signal_exit",
):
    return {
        "id": f"{round_number}-{index}",
        "round": round_number,
        "round_key": f"M5:{direction}:{stop_type}:stop_multiple:{exit_mode}",
        "timeframe": "M5",
        "direction": direction,
        "stop_type": stop_type,
        "target_type": "stop_multiple",
        "exit_mode": exit_mode,
        "parameters": {"channel_period": 5, "offset_ticks": 2}
        if parameters is None
        else parameters,
        "stop": stop,
        "target": target,
        "window": {"start": window[0], "end": window[1], "close": window[2]},
        "weekdays": list(weekdays),
        "trades": 70,
        "net": 70.0,
        "drawdown": 10.0,
        "best_fr": float(median_fr),
        "median_fr": float(median_fr),
        "members": 1,
        "good_marker": False,
        "to_scan": True,
        "reason": None,
    }


def family(family_id, **values):
    ranges = {name: values.pop(name) for name in ("parameters", "stop", "target")}
    return {
        "id": family_id,
        "timeframe": "M5",
        "target_types": ["stop_multiple"],
        **values,
        "ranges_to_test": ranges,
    }


def test_ties_order_by_median_fr_round_and_line_index():
    lines = [
        make_line(2, 1, 5.0, parameters={"channel_period": 5, "offset_ticks": 2}),
        make_line(1, 2, 5.0, parameters={"channel_period": 5, "offset_ticks": 2}),
        make_line(1, 1, 5.0, parameters={"channel_period": 5, "offset_ticks": 2}),
        make_line(3, 0, 6.0, parameters={"channel_period": 9, "offset_ticks": 4}),
    ]
    keys = {
        "2-1": [10, 11, 12, 13, 14],
        "1-2": [10, 11, 12, 13, 14],
        "1-1": [10, 11, 12, 13, 14],
        "3-0": [100, 101, 102, 103, 104],
    }
    result = form_families("M5", lines, keys, 0.7)
    expected = [
        family(
            "M5-0",
            rounds=[3],
            directions=["long"],
            stop_types=["points"],
            exit_modes=["no_signal_exit"],
            lines=1,
            best_fr=6.0,
            median_fr=6.0,
            parameters={
                "channel_period": {"min": 9, "max": 9},
                "offset_ticks": {"min": 4, "max": 4},
            },
            stop={"points": {"min": 100, "max": 100}},
            target={"min": 1.5, "max": 1.5},
            windows=[{"start": "09:00", "end": "10:00", "close": "10:00"}],
            weekday_groups=[["mon"]],
            cover_line_id="3-0",
            line_ids=["3-0"],
        ),
        family(
            "M5-1",
            rounds=[1, 2],
            directions=["long"],
            stop_types=["points"],
            exit_modes=["no_signal_exit"],
            lines=3,
            best_fr=5.0,
            median_fr=5.0,
            parameters={
                "channel_period": {"min": 5, "max": 5},
                "offset_ticks": {"min": 2, "max": 2},
            },
            stop={"points": {"min": 100, "max": 100}},
            target={"min": 1.5, "max": 1.5},
            windows=[{"start": "09:00", "end": "10:00", "close": "10:00"}],
            weekday_groups=[["mon"]],
            cover_line_id="1-1",
            line_ids=["1-1", "1-2", "2-1"],
        ),
    ]
    assert result == expected


def test_exact_limit_joins_and_just_below_starts_a_family():
    lines = [
        make_line(1, 0, 10.0),
        make_line(1, 1, 9.0),
        make_line(1, 2, 8.0),
    ]
    keys = {
        "1-0": list(range(70)),
        "1-1": list(range(100)),
        "1-2": [*range(69), *range(1000, 1029)],
    }
    result = form_families("M5", lines, keys, 0.7)
    assert [
        (item["cover_line_id"], item["line_ids"], item["lines"]) for item in result
    ] == [
        ("1-0", ["1-0", "1-1"], 2),
        ("1-2", ["1-2"], 1),
    ]
    assert result[0]["best_fr"] == 10.0
    assert result[0]["median_fr"] == 9.5
    assert result[1]["cover_line_id"] == "1-2"


def test_line_similar_to_member_but_not_to_cover_starts_a_family():
    lines = [
        make_line(1, 0, 10.0),
        make_line(1, 1, 9.0),
        make_line(1, 2, 8.0),
    ]
    keys = {
        "1-0": list(range(100)),
        "1-1": [*range(83), *range(1000, 1017)],
        "1-2": [*range(53), *range(1000, 1017)],
    }
    result = form_families("M5", lines, keys, 0.7)
    assert [(item["cover_line_id"], item["line_ids"]) for item in result] == [
        ("1-0", ["1-0", "1-1"]),
        ("1-2", ["1-2"]),
    ]
    assert sum(item["lines"] for item in result) == 3
    flat = [line_id for item in result for line_id in item["line_ids"]]
    assert len(flat) == len(set(flat)) == len(lines)


def test_mixed_stop_types_and_family_ranges():
    first = make_line(
        1,
        0,
        7.0,
        direction="long",
        stop_type="points",
        stop=100,
        target=1.5,
        parameters={"channel_period": 5, "offset_ticks": 2},
        window=("09:00", "10:00", "10:00"),
        weekdays=("mon", "tue"),
        exit_mode="no_signal_exit",
    )
    second = make_line(
        2,
        5,
        6.0,
        direction="short",
        stop_type="percent",
        stop=0.5,
        target=2.0,
        parameters={"channel_period": 8, "offset_ticks": 4},
        window=("10:00", "11:00", "11:30"),
        weekdays=("wed",),
        exit_mode="opposite_signal",
    )
    keys = {"1-0": list(range(70)), "2-5": list(range(100))}
    result = form_families("M5", [second, first], keys, 0.7)
    expected = [
        family(
            "M5-0",
            rounds=[1, 2],
            directions=["long", "short"],
            stop_types=["points", "percent"],
            exit_modes=["opposite_signal", "no_signal_exit"],
            lines=2,
            best_fr=7.0,
            median_fr=6.5,
            parameters={
                "channel_period": {"min": 5, "max": 8},
                "offset_ticks": {"min": 2, "max": 4},
            },
            stop={
                "points": {"min": 100, "max": 100},
                "percent": {"min": 0.5, "max": 0.5},
            },
            target={"min": 1.5, "max": 2.0},
            windows=[
                {"start": "09:00", "end": "10:00", "close": "10:00"},
                {"start": "10:00", "end": "11:00", "close": "11:30"},
            ],
            weekday_groups=[["mon", "tue"], ["wed"]],
            cover_line_id="1-0",
            line_ids=["1-0", "2-5"],
        )
    ]
    assert result == expected


def test_limit_accepts_fraction_and_rejects_bad_values():
    lines = [make_line(1, 0, 5.0), make_line(1, 1, 4.0)]
    keys = {"1-0": [1, 2], "1-1": [1, 2, 3, 4]}
    assert form_families("M5", lines, keys, Fraction(1, 2))[0]["lines"] == 2
    for bad in (0, -0.1, 1.1, True, float("nan")):
        with pytest.raises(ValueError):
            form_families("M5", lines, keys, bad)


def naive_form(timeframe, lines, keys, limit):
    ordered = sorted(
        lines,
        key=lambda line: (
            -float(line["median_fr"]),
            int(line["round"]),
            int(line["id"].split("-")[1]),
        ),
    )
    threshold = limit if isinstance(limit, Fraction) else Fraction(str(limit))
    groups = []
    for line in ordered:
        current = set(keys[line["id"]])
        placed = False
        for group in groups:
            cover = set(keys[group[0]["id"]])
            equal = len(current & cover)
            union = len(current | cover)
            if (
                union == 0
                or equal * threshold.denominator >= union * threshold.numerator
            ):
                group.append(line)
                placed = True
                break
        if not placed:
            groups.append([line])
    return [[line["id"] for line in group] for group in groups]


@pytest.mark.parametrize("limit", [0.3, 0.5, 0.7, 0.9])
def test_prefix_filter_matches_naive_grouping(limit):
    rng = random.Random(17)
    base = set(rng.sample(range(400), 40))
    lines = []
    keys = {}
    for index in range(60):
        line = make_line(1 + index // 10, index % 10, 100.0 - index)
        lines.append(line)
        if index == 0:
            sample = set(base)
        else:
            sample = set(rng.sample(range(400), rng.randint(5, 40)))
            pool = rng.choice([base, sample])
            sample |= set(rng.sample(sorted(pool), rng.randint(0, len(pool))))
        keys[line["id"]] = np.asarray(sorted(sample), dtype=np.int32)
    result = form_families("M5", lines, keys, limit)
    got = [item["line_ids"] for item in result]
    assert got == naive_form("M5", lines, keys, limit)


@pytest.mark.parametrize(
    "left,right",
    [
        ([], []),
        ([], [1, 2, 3]),
        ([1, 2, 3], []),
        ([1, 3, 5], [2, 4, 6]),
        ([1, 2, 3, 4, 5], [3, 5, 7]),
        ([10, 20], [10, 20, 30, 40, 50]),
        ([1, 2, 3], [1, 2, 3]),
    ],
)
def test_overlap_matches_python_sets(left, right):
    from strategy_lab.mining.families.grouping import _overlap

    a = np.asarray(left, dtype=np.int64)
    b = np.asarray(right, dtype=np.int64)
    assert _overlap(a, b) == len(set(left) & set(right))
