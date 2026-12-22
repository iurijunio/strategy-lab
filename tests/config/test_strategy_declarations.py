import json
from pathlib import Path

import pytest

import strategy_lab.strategies as strategy_registry
from strategy_lab.config.load import load_config
from strategy_lab.config.paths import factory_path
from strategy_lab.errors import SlabError
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


def expect_error(func, *args, code, file, field):
    with pytest.raises(SlabError) as info:
        func(*args)
    error = info.value
    assert (error.code, error.file, error.field) == (code, file, field)
    assert error.message and error.hint
    return error


def test_strategy_lookup_finds_channel_breakout():
    strategy = strategy_registry.get_strategy("channel_breakout")
    assert isinstance(strategy, Strategy)
    assert strategy.name == "channel_breakout"


@pytest.mark.parametrize("name", ["missing", "", "Bad", "a-b", "a b", "../x"])
def test_strategy_lookup_refuses_unknown(name):
    with pytest.raises(SlabError) as info:
        strategy_registry.get_strategy(name)
    error = info.value
    assert (error.code, error.file, error.field) == ("strategy_not_found", None, None)
    assert error.message and error.hint


def fake_strategies(monkeypatch):
    def make(name, max_value=None, own_exit=False):
        return Strategy(
            name=name,
            label=name,
            params=(
                ParamSpec(
                    name="size",
                    label="Size",
                    kind="signal",
                    type="int",
                    min=1,
                    max=max_value,
                    default=1,
                    step=1,
                    step_mode="fixed",
                ),
            ),
            warmup=lambda values: 0,
            signal=lambda *args: None,
            own_exit=own_exit,
        )

    table = {
        "limited": make("limited", max_value=10),
        "owning": make("owning", own_exit=True),
    }

    def get(name):
        if name in table:
            return table[name]
        raise strategy_registry.strategy_not_found(name)

    monkeypatch.setattr(strategy_registry, "get_strategy", get)
    return table


def test_parameter_above_maximum_refused_with_fake_strategy(tmp_path, monkeypatch):
    fake_strategies(monkeypatch)
    name = "strategies/limited"
    factory = {
        "exit_modes": ["reverse"],
        "instruments": {
            "alpha": {"size": {"default": {"from": 1, "to": 20, "step": 1}}}
        },
    }
    root = tmp_path / "project"
    write_json(factory_path(root, name), factory)
    expect_error(
        load_config,
        root,
        name,
        code="config_invalid_value",
        file="configs/defaults/strategies/limited.json",
        field="instruments.alpha.size.default.to",
    )


def test_own_exit_accepted_when_strategy_declares_it(tmp_path, monkeypatch):
    fake_strategies(monkeypatch)
    name = "strategies/owning"
    factory = {
        "exit_modes": ["own_exit"],
        "instruments": {
            "alpha": {"size": {"default": {"from": 1, "to": 10, "step": 1}}}
        },
    }
    root = tmp_path / "project"
    write_json(factory_path(root, name), factory)
    assert load_config(root, name).model.exit_modes == ["own_exit"]
