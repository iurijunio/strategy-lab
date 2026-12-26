from dataclasses import FrozenInstanceError

import pytest

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy, StrategyDeclaration


def spec(name="lookback", kind="signal"):
    return ParamSpec(
        name=name,
        label="Período",
        kind=kind,
        type="int",
        min=1,
        max=100,
        default=10,
        step=1,
        step_mode="fixed",
    )


def signal(*args):
    return args


def warmup(values):
    return values["lookback"]


def make_strategy(**overrides):
    data = {
        "name": "sample_breakout",
        "label": "Rompimento de amostra",
        "params": (spec(),),
        "warmup": warmup,
        "signal": signal,
    }
    data.update(overrides)
    return Strategy(**data)


def expect_strategy_error(reason, field, **overrides):
    with pytest.raises(ContractError) as exc:
        make_strategy(**overrides)
    error = exc.value
    assert error.reason == reason
    assert error.field == field
    assert error.strategy == overrides.get("name", "sample_breakout")
    return error


def test_valid_strategy_and_defaults():
    strategy = make_strategy()
    assert strategy.name == "sample_breakout"
    assert strategy.label == "Rompimento de amostra"
    assert strategy.params == (spec(),)
    assert strategy.own_exit is False
    assert strategy.warmup({"lookback": 30}) == 30
    assert callable(strategy.signal)
    assert strategy.signal(1, 2) == (1, 2)
    with pytest.raises(FrozenInstanceError):
        strategy.own_exit = True


def test_own_exit_accepted():
    strategy = make_strategy(own_exit=True)
    assert strategy.own_exit is True


def test_params_list_stored_as_tuple():
    strategy = make_strategy(params=[spec()])
    assert isinstance(strategy.params, tuple)
    assert strategy.params == (spec(),)


def test_with_signal_preserves_declaration():
    declaration = StrategyDeclaration(
        name="sample_breakout",
        label="Rompimento de amostra",
        params=[spec()],
        warmup=warmup,
        own_exit=True,
    )
    strategy = declaration.with_signal(signal)
    assert isinstance(strategy, Strategy)
    assert strategy.signal is signal
    assert strategy.name == declaration.name
    assert strategy.label == declaration.label
    assert strategy.params == declaration.params
    assert strategy.warmup is declaration.warmup
    assert strategy.own_exit is True


@pytest.mark.parametrize(
    "name", ["", "Sample", "has-dash", "has space", "dot.name", 12]
)
def test_invalid_name_rejected(name):
    with pytest.raises(ContractError) as exc:
        make_strategy(name=name)
    error = exc.value
    assert error.reason == "invalid_name"
    assert error.field == "name"
    assert error.strategy == (name if isinstance(name, str) else None)


@pytest.mark.parametrize("label", ["", "   ", "\t", 12])
def test_empty_label_rejected(label):
    expect_strategy_error("empty_label", "label", label=label)


def test_duplicate_parameter_rejected():
    expect_strategy_error(
        "duplicate_parameter",
        "lookback",
        params=(spec(), spec()),
    )


def test_exit_parameter_rejected():
    expect_strategy_error(
        "exit_parameter",
        "stop_points",
        params=(spec("stop_points", kind="exit"),),
    )


@pytest.mark.parametrize("params", [("lookback",), (spec(), 5), None])
def test_invalid_parameter_rejected(params):
    expect_strategy_error("invalid_parameter", "params", params=params)


@pytest.mark.parametrize("value", [None, 42, "signal"])
def test_non_callable_signal_rejected(value):
    expect_strategy_error("signal_not_callable", "signal", signal=value)


@pytest.mark.parametrize("value", [None, 10, "warmup"])
def test_non_callable_warmup_rejected(value):
    expect_strategy_error("invalid_warmup", "warmup", warmup=value)


@pytest.mark.parametrize("value", [0, 1, "yes", None])
def test_non_bool_own_exit_rejected(value):
    expect_strategy_error("invalid_own_exit", "own_exit", own_exit=value)
