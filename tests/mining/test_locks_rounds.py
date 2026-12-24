from strategy_lab.mining.planning.locks import LOCK_RULES, lock_reason
from strategy_lab.mining.planning.rounds import Gene, build_rounds, round_key


def options(**changes):
    base = {
        "timeframe": "M1",
        "direction": "both",
        "stop_type": "points",
        "target_type": "stop_multiple",
        "exit_mode": "opposite_signal",
    }
    base.update(changes)
    return base


def genes(timeframe, stop_type, target_type):
    size = {"M1": 2, "M5": 3}[timeframe]
    stop_count = 4 if stop_type == "points" else 5
    return (
        Gene("p1", tuple(range(size))),
        Gene(
            "stop",
            tuple(range(stop_count)),
        ),
        Gene(
            "target",
            tuple(range(2 if target_type == "stop_multiple" else 6)),
        ),
        Gene("window_start", ("09:00", "09:30")),
    )


def rounds_for(*, directions, exit_modes, timeframes=("M1",), stop_types=("points",)):
    return build_rounds(
        timeframes,
        directions,
        stop_types,
        ("stop_multiple",),
        exit_modes,
        genes,
    )


def test_reverse_requires_both_directions():
    assert lock_reason(options(direction="long", exit_mode="reverse")) is not None
    assert lock_reason(options(direction="short", exit_mode="reverse")) is not None
    assert lock_reason(options(direction="both", exit_mode="reverse")) is None
    assert lock_reason(options(direction="long", exit_mode="opposite_signal")) is None


def test_own_exit_is_locked_with_reason():
    for direction in ("long", "short", "both"):
        reason = lock_reason(options(direction=direction, exit_mode="own_exit"))
        assert reason is not None
        assert "own_exit" in reason


def test_lock_data_is_exposed_in_one_place():
    assert len(LOCK_RULES) >= 2
    assert all(rule.reason for rule in LOCK_RULES)


def find_removed(removed, **expected):
    for item in removed:
        if dict(item.combination) == expected:
            return item
    raise AssertionError(expected)


def test_build_rounds_locks_reverse_and_groups_removed():
    rounds, removed = rounds_for(
        directions=("long", "short", "both"),
        exit_modes=("opposite_signal", "no_signal_exit", "reverse"),
        timeframes=("M1", "M5"),
        stop_types=("points", "percent"),
    )
    assert len(rounds) == 2 * 7 * 2
    assert len({item.key for item in rounds}) == len(rounds)
    reverse_long = find_removed(removed, direction="long", exit_mode="reverse")
    reverse_short = find_removed(removed, direction="short", exit_mode="reverse")
    assert reverse_long.rounds_removed == 2 * 2
    assert reverse_short.rounds_removed == 2 * 2
    assert "both" in reverse_long.reason


def test_round_key_and_order_follow_lists():
    first = rounds_for(
        directions=("long", "short", "both"),
        exit_modes=("opposite_signal", "reverse"),
    )[0]
    assert round_key("M1", "both", "points", "stop_multiple", "reverse") == (
        "M1:both:points:stop_multiple:reverse"
    )
    assert first[0].key == "M1:long:points:stop_multiple:opposite_signal"
    assert [item.key for item in first] == [
        "M1:long:points:stop_multiple:opposite_signal",
        "M1:short:points:stop_multiple:opposite_signal",
        "M1:both:points:stop_multiple:opposite_signal",
        "M1:both:points:stop_multiple:reverse",
    ]


def test_changed_list_order_changes_round_order():
    exits = ("opposite_signal", "reverse")
    directions = ("long", "short", "both")
    first = rounds_for(directions=directions, exit_modes=exits)[0]
    second = rounds_for(directions=tuple(reversed(directions)), exit_modes=exits)[0]
    assert {item.key for item in first} == {item.key for item in second}
    assert [item.key for item in first] != [item.key for item in second]
    third = rounds_for(directions=directions, exit_modes=tuple(reversed(exits)))[0]
    assert [item.key for item in first] != [item.key for item in third]


def test_combinations_are_exact_integers():
    rounds, _ = rounds_for(
        directions=("long",),
        exit_modes=("opposite_signal",),
        timeframes=("M1",),
    )
    item = rounds[0]
    assert [gene.name for gene in item.genes] == [
        "p1",
        "stop",
        "target",
        "window_start",
    ]
    assert item.combinations == 2 * 4 * 2 * 2
    assert type(item.combinations) is int


def test_new_types_need_no_round_logic_change():
    rounds, removed = build_rounds(
        ("M1",),
        ("long", "both"),
        ("points", "atr"),
        ("stop_multiple", "average"),
        ("opposite_signal", "own_exit"),
        genes,
    )
    assert all(item.stop_type in ("points", "atr") for item in rounds)
    assert {item.target_type for item in rounds} == {"stop_multiple", "average"}
    assert not any(item.exit_mode == "own_exit" for item in rounds)
    own = find_removed(removed, exit_mode="own_exit")
    assert own.rounds_removed == 1 * 2 * 2 * 2
    assert any(item.stop_type == "atr" for item in rounds)
