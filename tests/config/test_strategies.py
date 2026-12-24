import json
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import factory_path, project_root, user_path
from strategy_lab.config.store import reset_value, set_value
from strategy_lab.errors import SlabError

NAME = "strategies/channel_breakout"
FACTORY_FILE = "configs/defaults/strategies/channel_breakout.json"
USER_FILE = "configs/strategies/channel_breakout.json"
RANGE = {"from": 10, "to": 500, "step": "10%", "test_zero": False}
MIN_WIDTH = {
    "M1": (150, 4500),
    "M2": (200, 2700),
    "M3": (250, 2700),
    "M5": (300, 3600),
    "M7": (350, 4300),
    "M9": (400, 4900),
    "M10": (450, 5100),
    "M11": (450, 5400),
    "M13": (500, 5900),
    "M15": (550, 6300),
    "M17": (600, 6600),
    "M20": (800, 7300),
    "M30": (1000, 9100),
    "M60": (1450, 12800),
}
FACTORY_TEXT = factory_path(project_root(), NAME).read_text(encoding="utf-8")


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


def make_root(tmp_path, factory=FACTORY_TEXT, user=None) -> Path:
    root = tmp_path / "project"
    (root / "configs" / "defaults").mkdir(parents=True, exist_ok=True)
    if factory is not None:
        write_json(factory_path(root, NAME), factory)
    if user is not None:
        write_json(user_path(root, NAME), user)
    return root


def expect_error(func, *args, code, file, field):
    with pytest.raises(SlabError) as info:
        func(*args)
    error = info.value
    assert (error.code, error.file, error.field) == (code, file, field)
    assert error.message and error.hint
    return error


def test_factory_strategy_loads_typed_ranges(factory_root):
    loaded = load_config(factory_root, NAME)
    model = loaded.model
    assert model.exit_modes == ["opposite_signal", "no_signal_exit", "reverse"]
    assert model.main_parameters is None
    win = model.instruments["win"]
    period = win["channel_period"]
    assert (period["default"].from_, period["default"].to, period["default"].step) == (
        5,
        400,
        "10%",
    )
    assert (period["M1"].from_, period["M1"].to, period["M1"].step) == (5, 2000, "10%")
    assert set(period) == {"default", "M1"}
    assert period["default"].test_zero is False
    offset = win["offset_ticks"]["default"]
    assert (offset.from_, offset.to, offset.step, offset.test_zero) == (0, 5, 1, False)
    assert set(win["offset_ticks"]) == {"default"}
    width = win["min_width_points"]
    assert set(width) == {"default", *MIN_WIDTH}
    assert (width["default"].from_, width["default"].to) == (300, 3600)
    for slot, bounds in MIN_WIDTH.items():
        item = width[slot]
        assert (item.from_, item.to, item.step, item.test_zero) == (
            *bounds,
            "25%",
            True,
        )
    assert all(entry.origin == "factory" for entry in loaded.fields.values())


def test_user_override_merges_nested_by_key(tmp_path):
    root = make_root(
        tmp_path,
        user={
            "instruments": {
                "win": {
                    "channel_period": {"M1": RANGE},
                    "offset_ticks": {"default": {"from": 1, "to": 3, "step": 1}},
                }
            }
        },
    )
    before = factory_path(root, NAME).read_bytes()
    loaded = load_config(root, NAME)
    assert factory_path(root, NAME).read_bytes() == before
    win = loaded.model.instruments["win"]
    assert win["channel_period"]["M1"].to == 500
    assert win["channel_period"]["default"].to == 400
    assert win["offset_ticks"]["default"].test_zero is False
    assert win["min_width_points"]["M60"].to == 12800
    assert loaded.model.exit_modes == ["opposite_signal", "no_signal_exit", "reverse"]
    assert loaded.fields["instruments"].origin == "user"
    assert loaded.fields["exit_modes"].origin == "factory"


def test_user_list_replaces_whole_list(tmp_path):
    root = make_root(tmp_path, user={"exit_modes": ["reverse"]})
    loaded = load_config(root, NAME)
    assert loaded.model.exit_modes == ["reverse"]
    assert loaded.fields["exit_modes"].origin == "user"


def test_user_missing_uses_factory(tmp_path):
    loaded = load_config(make_root(tmp_path), NAME)
    assert loaded.model.instruments["win"]["channel_period"]["default"].from_ == 5


def test_user_add_asset_with_full_param_set_loads(tmp_path):
    asset = {
        "channel_period": {
            "default": {"from": 5, "to": 50, "step": 5, "test_zero": False}
        },
        "offset_ticks": {"default": {"from": 0, "to": 2, "step": 1, "test_zero": True}},
        "min_width_points": {
            "default": {"from": 0, "to": 100, "step": 10, "test_zero": True}
        },
    }
    root = make_root(tmp_path, user={"instruments": {"alpha": asset}})
    loaded = load_config(root, NAME)
    assert (
        loaded.model.instruments["alpha"]["offset_ticks"]["default"].test_zero is True
    )
    assert loaded.model.instruments["win"]["channel_period"]["default"].from_ == 5


@pytest.mark.parametrize(
    ("override", "field"),
    [
        (
            {"from": 500, "to": 100, "step": "10%"},
            "instruments.win.channel_period.M1.from",
        ),
        ({"from": 0, "to": 400, "step": 1}, "instruments.win.channel_period.M1.from"),
        ({"from": 5.5, "to": 50, "step": 1}, "instruments.win.channel_period.M1.from"),
        ({"from": 5, "to": 50, "step": 0.5}, "instruments.win.channel_period.M1.step"),
        ({"from": 5, "to": 50, "step": 0}, "instruments.win.channel_period.M1.step"),
        (
            {"from": 5, "to": 50, "step": "abc"},
            "instruments.win.channel_period.M1.step",
        ),
        ({"from": 5, "to": 50, "step": "0%"}, "instruments.win.channel_period.M1.step"),
        ({"from": "5", "to": 50, "step": 1}, "instruments.win.channel_period.M1.from"),
        (
            {"from": 5, "to": 50, "step": 1, "test_zero": True},
            "instruments.win.channel_period.M1.test_zero",
        ),
        (
            {"from": 5, "to": 50, "step": 1, "extra": 1},
            "instruments.win.channel_period.M1.extra",
        ),
        ({"from": 5, "to": 50}, "instruments.win.channel_period.M1.step"),
        (
            {"from": 5, "to": 2**63, "step": "10%"},
            "instruments.win.channel_period.M1.to",
        ),
        (
            {"from": 5, "to": 50, "step": 2**63},
            "instruments.win.channel_period.M1.step",
        ),
    ],
)
def test_bad_user_range_refused_with_dotted_field(tmp_path, override, field):
    root = make_root(
        tmp_path,
        user={"instruments": {"win": {"channel_period": {"M1": override}}}},
    )
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=field,
    )


def test_relative_step_from_zero_refused(tmp_path):
    override = {"from": 0, "to": 5, "step": "10%", "test_zero": False}
    root = make_root(
        tmp_path, user={"instruments": {"win": {"offset_ticks": {"default": override}}}}
    )
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="instruments.win.offset_ticks.default.from",
    )


def test_bad_factory_nested_value_points_to_factory_file(tmp_path):
    factory = json.loads(FACTORY_TEXT)
    factory["instruments"]["win"]["channel_period"]["M1"]["from"] = 9000
    root = make_root(tmp_path, factory=factory)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=FACTORY_FILE,
        field="instruments.win.channel_period.M1.from",
    )


def test_user_override_three_levels_deep_points_to_user_file(tmp_path):
    override = {"from": 500, "to": 100, "step": "10%", "test_zero": False}
    root = make_root(
        tmp_path,
        user={"instruments": {"win": {"channel_period": {"M1": override}}}},
    )
    error = expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="instruments.win.channel_period.M1.from",
    )
    assert "from" in error.message.lower()
    assert "to" in error.message.lower()


def test_unknown_parameter_refused(tmp_path):
    root = make_root(
        tmp_path,
        user={
            "instruments": {
                "win": {"bogus": {"default": {"from": 1, "to": 2, "step": 1}}}
            }
        },
    )
    error = expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="instruments.win.bogus",
    )
    assert "bogus" in error.message


def test_missing_parameter_for_new_asset_refused(tmp_path):
    asset = {
        "channel_period": {"default": {"from": 5, "to": 50, "step": 5}},
    }
    root = make_root(tmp_path, user={"instruments": {"alpha": asset}})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="instruments.alpha.offset_ticks",
    )


def test_parameter_without_default_range_refused(tmp_path):
    asset = {
        "channel_period": {"M1": {"from": 5, "to": 50, "step": 5}},
        "offset_ticks": {"default": {"from": 0, "to": 2, "step": 1}},
        "min_width_points": {"default": {"from": 0, "to": 100, "step": 10}},
    }
    root = make_root(tmp_path, user={"instruments": {"alpha": asset}})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="instruments.alpha.channel_period.default",
    )


@pytest.mark.parametrize(
    "slot", ["bad", "M0", "M1441", "M5x", "default ", "M" + "1" * 5000]
)
def test_bad_timeframe_slot_refused(tmp_path, slot):
    bad = {"from": 5, "to": 50, "step": 5}
    root = make_root(
        tmp_path,
        user={"instruments": {"win": {"channel_period": {slot: bad}}}},
    )
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=f"instruments.win.channel_period.{slot}",
    )


@pytest.mark.parametrize(
    "modes",
    [[], ["bogus"], ["reverse", "reverse"], ["opposite_signal", "opposite_signal"]],
)
def test_bad_exit_modes_refused(tmp_path, modes):
    root = make_root(tmp_path, user={"exit_modes": modes})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="exit_modes",
    )


def test_own_exit_refused_when_strategy_does_not_declare_it(tmp_path):
    root = make_root(tmp_path, user={"exit_modes": ["own_exit"]})
    error = expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="exit_modes",
    )
    assert "own_exit" in error.message


@pytest.mark.parametrize("asset", ["Bad", "bad-name", "bad name", ""])
def test_invalid_instrument_entry_name_refused(tmp_path, asset):
    root = make_root(tmp_path, user={"instruments": {asset: {}}})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=f"instruments.{asset}",
    )


def test_main_parameters_optional_and_checked(tmp_path):
    root = make_root(
        tmp_path, user={"main_parameters": ["channel_period", "offset_ticks"]}
    )
    assert load_config(root, NAME).model.main_parameters == [
        "channel_period",
        "offset_ticks",
    ]
    for bad in (["bogus"], ["channel_period", "channel_period"]):
        root = make_root(tmp_path / str(len(str(bad))), user={"main_parameters": bad})
        expect_error(
            load_config,
            root,
            NAME,
            code="config_invalid_value",
            file=USER_FILE,
            field="main_parameters",
        )


def test_empty_instruments_refused(tmp_path):
    factory = json.loads(FACTORY_TEXT)
    factory["instruments"] = {}
    root = make_root(tmp_path, factory=factory)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=FACTORY_FILE,
        field="instruments",
    )


def test_unknown_strategy_and_invalid_name(tmp_path):
    root = make_root(tmp_path)
    write_json(factory_path(root, "strategies/missing"), FACTORY_TEXT)
    expect_error(
        load_config,
        root,
        "strategies/missing",
        code="strategy_not_found",
        file=None,
        field=None,
    )
    expect_error(
        load_config,
        root,
        "strategies/Bad",
        code="config_not_found",
        file=None,
        field=None,
    )


def test_missing_factory_strategy_file_refused(tmp_path):
    root = make_root(tmp_path, factory=None)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_not_found",
        file=FACTORY_FILE,
        field=None,
    )


def test_set_and_reset_nested_strategy_path(tmp_path):
    root = make_root(tmp_path)
    loaded = set_value(root, NAME, "instruments.win.channel_period.M1", RANGE)
    path = user_path(root, NAME)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data == {"instruments": {"win": {"channel_period": {"M1": RANGE}}}}
    assert loaded.model.instruments["win"]["channel_period"]["M1"].to == 500
    assert loaded.model.instruments["win"]["channel_period"]["default"].to == 400
    loaded = reset_value(root, NAME, "instruments.win.channel_period.M1")
    assert not path.exists()
    assert loaded.model.instruments["win"]["channel_period"]["M1"].to == 2000


def test_reset_nested_path_repairs_only_bad_field(tmp_path):
    override = {"from": 500, "to": 100, "step": "10%", "test_zero": False}
    user = {
        "instruments": {"win": {"channel_period": {"M1": override}}},
        "exit_modes": ["reverse"],
    }
    root = make_root(tmp_path, user=user)
    loaded = reset_value(root, NAME, "instruments.win.channel_period.M1")
    assert loaded.model.instruments["win"]["channel_period"]["M1"].to == 2000
    assert loaded.model.exit_modes == ["reverse"]
    data = json.loads(user_path(root, NAME).read_text(encoding="utf-8"))
    assert data == {"exit_modes": ["reverse"]}
