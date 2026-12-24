from itertools import product
from pathlib import Path

import pytest

from strategy_lab.mining.files.round_files import round_paths


def test_round_paths_uses_readable_timeframe_and_name(tmp_path):
    folder = tmp_path / "searches/win/channel_breakout/0001_2026-12-24"
    regions, lines = round_paths(folder, "M5:both:percent:stop_multiple:reverse")
    assert regions == folder / "M5" / "both-percent-reverse.regions.parquet"
    assert lines == folder / "M5" / "both-percent-reverse.lines.parquet"


def test_round_paths_are_unique_for_every_round_key(tmp_path):
    timeframes = ["M1", "M5", "M15", "M1440"]
    directions = ["long", "short", "both"]
    stops = ["points", "percent"]
    targets = ["stop_multiple", "fixed_target", "atr_multiple"]
    exits = ["opposite_signal", "no_signal_exit", "reverse", "own_exit"]
    paths = {}
    for timeframe, direction, stop, target, exit_mode in product(
        timeframes, directions, stops, targets, exits
    ):
        key = ":".join((timeframe, direction, stop, target, exit_mode))
        regions, lines = round_paths(tmp_path, key)
        assert regions.parent.name == timeframe
        assert regions.parent == lines.parent
        if target == "stop_multiple":
            assert target not in regions.name
        else:
            assert target in regions.name
        assert regions not in paths
        paths[regions] = key
    assert len(paths) == 4 * 3 * 2 * 3 * 4


@pytest.mark.parametrize(
    "key",
    [
        None,
        "",
        "M1:long:points:stop_multiple",
        "M1:long:points:stop_multiple:reverse:extra",
        "M0:long:points:stop_multiple:reverse",
        "M1441:long:points:stop_multiple:reverse",
        "m1:long:points:stop_multiple:reverse",
        "M01:long:points:stop_multiple:reverse",
        ":long:points:stop_multiple:reverse",
        "M1:long:points::reverse",
        "M1:long:points:stop_multiple:",
        "M1:Long:points:stop_multiple:reverse",
        "M1:long:points:stop_multiple:reverse/../x",
        "M1:long:points:stop_multiple:reverse\\x",
        "M1:..:points:stop_multiple:reverse",
        "M1:long:points:stop_multiple:reverse-extra",
        "M1:long:points:stop multiple:reverse",
    ],
)
def test_malformed_round_keys_are_refused(tmp_path, key):
    with pytest.raises(ValueError):
        round_paths(tmp_path, key)
