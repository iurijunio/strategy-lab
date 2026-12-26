import json
import shutil
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import factory_path, project_root, user_path
from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.plan import plan_payload, search_plan
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy

STOP_LIST = [
    100,
    125,
    155,
    195,
    245,
    305,
    380,
    475,
    595,
    745,
    930,
    1165,
    1400,
]
TARGET_LIST = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0]


def write_json(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def defaults_root(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    shutil.copytree(
        project_root() / "configs" / "defaults", root / "configs" / "defaults"
    )
    return root


def make_strategy(name: str, count: int) -> Strategy:
    params = tuple(
        ParamSpec(
            name=f"p{index}",
            label=f"Param {index}",
            kind="signal",
            type="int",
            min=0,
            max=None,
            default=1,
            step=1,
            step_mode="fixed",
        )
        for index in range(1, count + 1)
    )
    return Strategy(
        name=name,
        label=name,
        params=params,
        warmup=lambda values: 0,
        signal=lambda *args: None,
    )


def register_strategies(monkeypatch, *strategies) -> None:
    import strategy_lab.strategies as registry

    table = {strategy.name: strategy for strategy in strategies}

    def get(name: str) -> Strategy:
        if name in table:
            return table[name]
        raise registry.strategy_not_found(name)

    monkeypatch.setattr(registry, "get_strategy", get)
    monkeypatch.setattr(registry, "get_declaration", get)


def range_dict(from_, to, step, *, test_zero=None) -> dict:
    item = {"from": from_, "to": to, "step": step}
    if test_zero is not None:
        item["test_zero"] = test_zero
    return item


def option_values(round_item, gene_name):
    for gene in round_item.genes:
        if gene.name == gene_name:
            return list(gene.values)
    raise AssertionError(gene_name)


def expect_error(func, *args, code, file, field):
    with pytest.raises(SlabError) as info:
        func(*args)
    error = info.value
    assert (error.code, error.file, error.field) == (code, file, field)
    assert error.message and error.hint
    return error


def sheet_base(root):
    return json.loads(factory_path(root, "instruments/win").read_text(encoding="utf-8"))


def test_factory_plan_has_182_rounds_in_fixed_order(tmp_path):
    root = defaults_root(tmp_path)
    plan = search_plan(root, "channel_breakout", "win")
    assert plan.total_rounds == 182
    keys = [item.key for item in plan.rounds]
    assert len(set(keys)) == 182
    assert keys[0] == "M1:long:points:stop_multiple:opposite_signal"
    assert keys[-1] == "M30:both:percent:stop_multiple:reverse"
    assert not (root / "data").exists()
    assert plan.total_combinations == sum(item.combinations for item in plan.rounds)
    first = plan.rounds[0]
    assert [gene.name for gene in first.genes] == [
        "channel_period",
        "offset_ticks",
        "min_width_points",
        "stop",
        "target",
        "window_start",
    ]
    assert option_values(first, "stop") == STOP_LIST
    assert option_values(first, "target") == TARGET_LIST
    starts = option_values(first, "window_start")
    assert len(starts) == 18
    assert starts[0] == "09:00" and starts[-1] == "17:30"
    sizes = {}
    for item in plan.rounds:
        sizes.setdefault(item.timeframe, len(option_values(item, "channel_period")))
    assert sizes["M1"] == 62
    assert all(size == 45 for name, size in sizes.items() if name != "M1")
    m1 = next(item for item in plan.rounds if item.timeframe == "M1")
    m5 = next(item for item in plan.rounds if item.timeframe == "M5")
    assert option_values(m1, "channel_period")[-1] == 2000
    assert option_values(m5, "channel_period")[-1] == 400
    assert first.combinations == (
        len(option_values(first, "channel_period"))
        * len(option_values(first, "offset_ticks"))
        * len(option_values(first, "min_width_points"))
        * len(STOP_LIST)
        * len(TARGET_LIST)
        * 18
    )
    assert len(plan.removed) == 2
    assert plan.warnings == ()
    assert plan.last_entry_time == "18:00"
    assert plan.forced_close_time == "18:00"
    for direction in ("long", "short"):
        entry = next(
            item
            for item in plan.removed
            if dict(item.combination)
            == {"direction": direction, "exit_mode": "reverse"}
        )
        assert entry.rounds_removed == 26
        assert "reverse" in entry.reason
        assert "both" in entry.reason


def test_plan_payload_shape(tmp_path):
    root = defaults_root(tmp_path)
    plan = search_plan(root, "channel_breakout", "win")
    payload = plan_payload(plan)
    assert payload["total_rounds"] == 182
    assert payload["total_combinations"] == plan.total_combinations
    assert len(payload["rounds"]) == 182
    first = payload["rounds"][0]
    assert first["key"] == "M1:long:points:stop_multiple:opposite_signal"
    assert first["combinations"] == plan.rounds[0].combinations
    assert list(first["options"]) == [
        "channel_period",
        "offset_ticks",
        "min_width_points",
        "stop",
        "target",
        "window_start",
    ]
    assert first["options"]["stop"] == STOP_LIST
    assert payload["warnings"] == []
    removed = payload["removed"]
    assert len(removed) == 2
    entry = removed[0]
    assert entry["combination"]["direction"] == "long"
    assert entry["combination"]["exit_mode"] == "reverse"
    assert entry["reason"]
    assert entry["rounds_removed"] == 26


def test_timeframe_range_overrides_default(tmp_path, monkeypatch):
    root = defaults_root(tmp_path)
    register_strategies(monkeypatch, make_strategy("strategy_two", 1))
    sheet = sheet_base(root)
    sheet.update(
        {
            "source_folder": "ALPHA_N",
            "source_symbol": "ALPHA$N",
            "price_scale": 100,
            "tick_size": 0.5,
            "timeframes": ["M5", "M15"],
            "trading_days": ["mon", "tue", "wed", "thu", "fri"],
            "first_entry_time": "09:00",
            "last_entry_time": "10:30",
            "forced_close_time": "10:30",
            "stop_points": {
                "default": range_dict(10, 100, "25%"),
                "M5": range_dict(20, 200, "25%"),
            },
        }
    )
    write_json(factory_path(root, "instruments/alpha"), sheet)
    strategy_config = {
        "exit_modes": ["opposite_signal"],
        "instruments": {
            "alpha": {
                "p1": {
                    "default": range_dict(5, 20, "10%", test_zero=False),
                    "M5": range_dict(5, 40, "10%", test_zero=False),
                }
            }
        },
    }
    write_json(factory_path(root, "strategies/strategy_two"), strategy_config)
    plan = search_plan(root, "strategy_two", "alpha")
    assert plan.total_rounds == 12
    m5 = next(item for item in plan.rounds if item.timeframe == "M5")
    m15 = next(item for item in plan.rounds if item.timeframe == "M15")
    assert option_values(m5, "p1")[-1] == 40
    assert option_values(m15, "p1")[-1] == 20
    assert option_values(m5, "stop")[-1] == 200
    assert option_values(m15, "stop")[-1] == 100
    assert len(option_values(m5, "window_start")) == 3


def test_four_parameters_need_exactly_two_valid_main_parameters(tmp_path, monkeypatch):
    root = defaults_root(tmp_path)
    register_strategies(monkeypatch, make_strategy("four_params", 4))
    instruments = {
        "win": {f"p{index}": {"default": range_dict(1, 3, 1)} for index in range(1, 5)}
    }
    missing = {"exit_modes": ["opposite_signal"], "instruments": instruments}
    write_json(factory_path(root, "strategies/four_params"), missing)
    expect_error(
        search_plan,
        root,
        "four_params",
        "win",
        code="config_invalid_value",
        file="configs/defaults/strategies/four_params.json",
        field="main_parameters",
    )
    three = dict(missing, main_parameters=["p1", "p2", "p3"])
    write_json(factory_path(root, "strategies/four_params"), three)
    expect_error(
        search_plan,
        root,
        "four_params",
        "win",
        code="config_invalid_value",
        file="configs/defaults/strategies/four_params.json",
        field="main_parameters",
    )
    one = dict(missing, main_parameters=["p1"])
    write_json(factory_path(root, "strategies/four_params"), one)
    expect_error(
        search_plan,
        root,
        "four_params",
        "win",
        code="config_invalid_value",
        file="configs/defaults/strategies/four_params.json",
        field="main_parameters",
    )
    good = dict(missing, main_parameters=["p1", "p2"])
    write_json(factory_path(root, "strategies/four_params"), good)
    plan = search_plan(root, "four_params", "win")
    assert plan.total_rounds == 78
    assert [gene.name for gene in plan.rounds[0].genes] == [
        "p1",
        "p2",
        "p3",
        "p4",
        "stop",
        "target",
        "window_start",
    ]


def test_instrument_without_search_fields_refused(tmp_path):
    root = defaults_root(tmp_path)
    old = {
        "source_folder": "BETA_N",
        "source_symbol": "BETA$N",
        "price_scale": 100,
        "tick_size": 0.5,
        "point_value": 2.5,
        "currency": "USD",
        "timezone": "UTC",
        "clock_offset_minutes": 0,
        "brokerage": 0.0,
        "fees": 0.25,
        "slippage_ticks": 1,
        "holdout_months": 6,
    }
    write_json(factory_path(root, "instruments/beta"), old)
    expect_error(
        search_plan,
        root,
        "channel_breakout",
        "beta",
        code="config_invalid_value",
        file="configs/defaults/instruments/beta.json",
        field="timeframes",
    )


def test_strategy_without_ranges_for_instrument_refused(tmp_path, monkeypatch):
    root = defaults_root(tmp_path)
    register_strategies(monkeypatch, make_strategy("no_win", 1))
    config = {
        "exit_modes": ["opposite_signal"],
        "instruments": {"alpha": {"p1": {"default": range_dict(1, 3, 1)}}},
    }
    write_json(factory_path(root, "strategies/no_win"), config)
    expect_error(
        search_plan,
        root,
        "no_win",
        "win",
        code="config_invalid_value",
        file="configs/defaults/strategies/no_win.json",
        field="instruments.win",
    )


def test_no_round_left_after_locks_refused(tmp_path):
    root = defaults_root(tmp_path)
    write_json(user_path(root, "search"), {"directions": ["long"]})
    write_json(
        user_path(root, "strategies/channel_breakout"),
        {"exit_modes": ["reverse"]},
    )
    expect_error(
        search_plan,
        root,
        "channel_breakout",
        "win",
        code="config_invalid_value",
        file="configs/strategies/channel_breakout.json",
        field="exit_modes",
    )


def test_misaligned_times_are_rounded_with_warnings_in_plan_and_start(tmp_path):
    root = defaults_root(tmp_path)
    write_json(
        user_path(root, "instruments/win"),
        {"last_entry_time": "17:50", "forced_close_time": "18:10"},
    )
    plan = search_plan(root, "channel_breakout", "win")
    assert plan.last_entry_time == "17:30"
    assert plan.forced_close_time == "18:00"
    starts = option_values(plan.rounds[0], "window_start")
    assert len(starts) == 17
    assert starts[-1] == "17:00"
    payload = plan_payload(plan)
    assert len(payload["warnings"]) == 2
    last_warning = payload["warnings"][0]
    close_warning = payload["warnings"][1]
    assert last_warning["code"] and close_warning["code"]
    assert "last_entry_time" in last_warning["message"]
    assert "17:50" in last_warning["message"]
    assert "17:30" in last_warning["message"]
    assert "30" in last_warning["message"]
    assert "forced_close_time" in close_warning["message"]
    assert "18:10" in close_warning["message"]
    assert "18:00" in close_warning["message"]
    assert "30" in close_warning["message"]
    from strategy_lab.jobs.manage.start import start_search

    started = start_search(root, "channel_breakout", "win")
    assert started["state"] == "queued"
    assert started["warnings"] == payload["warnings"]


def test_less_than_one_step_after_adjustment_refused_by_plan_and_start(tmp_path):
    root = defaults_root(tmp_path)
    write_json(
        user_path(root, "instruments/win"),
        {"last_entry_time": "09:20", "forced_close_time": "09:20"},
    )
    error = expect_error(
        search_plan,
        root,
        "channel_breakout",
        "win",
        code="config_invalid_value",
        file="configs/instruments/win.json",
        field="last_entry_time",
    )
    assert "time_step_minutes" in error.hint
    with pytest.raises(SlabError) as info:
        from strategy_lab.jobs.manage.start import start_search

        start_search(root, "channel_breakout", "win")
    assert (info.value.code, info.value.file, info.value.field) == (
        "config_invalid_value",
        "configs/instruments/win.json",
        "last_entry_time",
    )
    assert not (root / "data" / "slab.db").exists()


def test_forced_close_before_last_entry_as_configured_refused(tmp_path):
    root = defaults_root(tmp_path)
    write_json(user_path(root, "instruments/win"), {"forced_close_time": "17:59"})
    expect_error(
        search_plan,
        root,
        "channel_breakout",
        "win",
        code="config_invalid_value",
        file="configs/instruments/win.json",
        field="forced_close_time",
    )


def test_min_weekdays_above_trading_days_refused_by_plan(tmp_path):
    root = defaults_root(tmp_path)
    write_json(user_path(root, "instruments/win"), {"trading_days": ["mon"]})
    error = expect_error(
        search_plan,
        root,
        "channel_breakout",
        "win",
        code="config_invalid_value",
        file="configs/instruments/win.json",
        field="trading_days",
    )
    assert "min_weekdays" in error.hint


def test_min_weekdays_equal_to_trading_days_is_accepted(tmp_path):
    root = defaults_root(tmp_path)
    write_json(user_path(root, "instruments/win"), {"trading_days": ["mon", "tue"]})
    write_json(user_path(root, "search"), {"min_weekdays": 2})
    plan = search_plan(root, "channel_breakout", "win")
    assert plan.total_rounds == 182


def test_gigantic_range_refused_by_plan(tmp_path, monkeypatch):
    root = defaults_root(tmp_path)
    register_strategies(monkeypatch, make_strategy("huge", 1))
    config = {
        "exit_modes": ["opposite_signal"],
        "instruments": {
            "win": {"p1": {"default": {"from": 0, "to": 20000, "step": 1}}}
        },
    }
    write_json(factory_path(root, "strategies/huge"), config)
    error = expect_error(
        search_plan,
        root,
        "huge",
        "win",
        code="config_invalid_value",
        file="configs/defaults/strategies/huge.json",
        field="instruments.win.p1.default.step",
    )
    assert "step" in error.hint.lower()
