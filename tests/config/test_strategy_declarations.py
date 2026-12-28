import json
from dataclasses import fields, replace
from pathlib import Path
from types import SimpleNamespace

import pytest

import strategy_lab.strategies as strategy_registry
from strategy_lab.config.load import load_config
from strategy_lab.config.paths import factory_path
from strategy_lab.errors import SlabError
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy, StrategyDeclaration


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


@pytest.mark.parametrize("name", ["missing", "", "Bad", "a-b", "a b", "../x"])
def test_declaration_lookup_refuses_unknown(name):
    with pytest.raises(SlabError) as info:
        strategy_registry.get_declaration(name)
    error = info.value
    assert (error.code, error.file, error.field) == ("strategy_not_found", None, None)
    assert error.message and error.hint


def changed_strategy(declaration, field):
    data = {
        item.name: getattr(declaration, item.name)
        for item in fields(StrategyDeclaration)
    }
    if field == "name":
        data["name"] = "other_strategy"
    elif field == "label":
        data["label"] = "Other"
    elif field == "params":
        data["params"] = (replace(declaration.params[0], label="Other"),)
    elif field == "warmup":
        data["warmup"] = lambda values: 1
    else:
        data["own_exit"] = not declaration.own_exit
    data["signal"] = lambda *args: None
    return Strategy(**data)


@pytest.mark.parametrize("field", ["name", "label", "params", "warmup", "own_exit"])
def test_full_strategy_must_match_declaration(monkeypatch, field):
    declaration = strategy_registry.get_declaration("channel_breakout")
    other = changed_strategy(declaration, field)

    class Info:
        name = "channel_breakout"

    monkeypatch.setattr(
        strategy_registry.pkgutil,
        "iter_modules",
        lambda path: [Info()],
    )
    monkeypatch.setattr(
        strategy_registry.importlib,
        "import_module",
        lambda name: SimpleNamespace(
            declaration=declaration, build_strategy=lambda: other
        ),
    )
    with pytest.raises(SlabError) as info:
        strategy_registry.get_strategy("channel_breakout")
    assert info.value.code == "strategy_invalid"
    assert info.value.message and info.value.hint


@pytest.mark.parametrize("builder", [None, 42])
def test_strategy_without_callable_build_strategy_is_invalid(monkeypatch, builder):
    declaration = strategy_registry.get_declaration("channel_breakout")
    module = SimpleNamespace(declaration=declaration)
    if builder is not None:
        module.build_strategy = builder

    class Info:
        name = "channel_breakout"

    monkeypatch.setattr(
        strategy_registry.pkgutil,
        "iter_modules",
        lambda path: [Info()],
    )
    monkeypatch.setattr(
        strategy_registry.importlib,
        "import_module",
        lambda name: module,
    )
    with pytest.raises(SlabError) as info:
        strategy_registry.get_strategy("channel_breakout")
    error = info.value
    assert error.code == "strategy_invalid"
    assert "channel_breakout" in error.message
    assert "build_strategy" in error.message
    assert error.hint and "build_strategy" in error.hint


def test_declaration_matches_full_strategy():
    declaration = strategy_registry.get_declaration("channel_breakout")
    strategy = strategy_registry.get_strategy("channel_breakout")
    assert isinstance(declaration, StrategyDeclaration)
    assert isinstance(strategy, Strategy)
    assert declaration is not strategy
    for field in ("name", "label", "params", "warmup", "own_exit"):
        assert getattr(strategy, field) == getattr(declaration, field)
    assert [item.name for item in strategy_registry.list_declarations()] == [
        "channel_breakout"
    ]


def install_strategy(monkeypatch, strategy):
    class Info:
        name = strategy.name

    monkeypatch.setattr(
        strategy_registry.pkgutil,
        "iter_modules",
        lambda path: [Info()],
    )
    monkeypatch.setattr(
        strategy_registry.importlib,
        "import_module",
        lambda name: SimpleNamespace(
            declaration=strategy, build_strategy=lambda: strategy
        ),
    )


@pytest.mark.parametrize("reserved", ["stop", "target", "window_start"])
def test_reserved_parameter_name_refused_when_loading_strategy(monkeypatch, reserved):
    strategy = Strategy(
        name="reserved_probe",
        label="Reserved probe",
        params=(
            ParamSpec(
                name=reserved,
                label="Reserved",
                kind="signal",
                type="int",
                min=1,
                max=None,
                default=1,
                step=1,
                step_mode="fixed",
            ),
        ),
        warmup=lambda values: 0,
        signal=lambda *args: None,
    )
    install_strategy(monkeypatch, strategy)
    with pytest.raises(SlabError) as info:
        strategy_registry.get_strategy("reserved_probe")
    error = info.value
    assert error.code == "strategy_invalid"
    assert "reserved_probe" in error.message
    assert reserved in error.message
    assert error.hint and "reserved" in error.hint.lower()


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
    monkeypatch.setattr(strategy_registry, "get_declaration", get)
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
