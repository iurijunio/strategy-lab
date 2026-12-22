from dataclasses import FrozenInstanceError

import pytest

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import ParamSpec


def param(**overrides):
    data = {
        "name": "lookback",
        "label": "Período",
        "kind": "signal",
        "type": "int",
        "min": 3,
        "max": 400,
        "default": 20,
        "step": 1,
        "step_mode": "fixed",
    }
    data.update(overrides)
    return ParamSpec(**data)


def expect_error(reason, field, **overrides):
    with pytest.raises(ContractError) as exc:
        param(**overrides)
    error = exc.value
    assert error.reason == reason
    assert error.field == field
    assert error.strategy is None
    return error


def test_valid_param_is_frozen_and_equal():
    first = param()
    second = param()
    assert first == second
    assert first.name == "lookback"
    assert first.label == "Período"
    assert first.kind == "signal"
    assert first.type == "int"
    assert (first.min, first.max, first.default, first.step) == (3, 400, 20, 1)
    assert first.step_mode == "fixed"
    with pytest.raises(FrozenInstanceError):
        first.step = 2


def test_float_and_exit_param_accepted():
    spec = param(
        name="exit_percent",
        label="Saída",
        kind="exit",
        type="float",
        min=0.0,
        max=50.0,
        default=0.5,
        step=0.5,
        step_mode="relative",
    )
    assert spec.type == "float"
    assert spec.kind == "exit"
    assert spec.step_mode == "relative"


def test_integer_literals_accepted_for_float_param():
    spec = param(type="float", min=0, max=10, default=1, step=2)
    assert spec.min == 0
    assert spec.max == 10
    assert spec.default == 1
    assert spec.step == 2


def test_inclusive_bounds_and_equal_limits_accepted():
    equal = param(min=5, max=5, default=5)
    assert (equal.min, equal.max, equal.default) == (5, 5, 5)
    assert param(default=3).default == 3
    assert param(default=400).default == 400


def test_missing_max_means_no_maximum():
    integer = param(max=None)
    assert integer.max is None
    floating = param(
        type="float",
        min=0.0,
        max=None,
        default=0.5,
        step=0.5,
        step_mode="relative",
    )
    assert floating.max is None


def test_missing_max_still_checks_default_and_min():
    expect_error("default_out_of_range", "default", max=None, default=2)
    expect_error("wrong_type", "min", max=None, min="3")


@pytest.mark.parametrize(
    "name",
    [
        "",
        "Lookback",
        "has space",
        "with-dash",
        "dot.name",
        "tilde~",
        "açao",
        "path/name",
        12,
    ],
)
def test_invalid_name_rejected(name):
    expect_error("invalid_name", "name", name=name)


@pytest.mark.parametrize("label", ["", "   ", "\t", 12])
def test_empty_label_rejected(label):
    expect_error("empty_label", "label", label=label)


@pytest.mark.parametrize("kind", ["entry", "SIGNAL", "", None])
def test_invalid_kind_rejected(kind):
    expect_error("invalid_kind", "kind", kind=kind)


@pytest.mark.parametrize("value_type", ["decimal", "integer", "INT", "", None])
def test_invalid_type_rejected(value_type):
    expect_error("invalid_type", "type", type=value_type)


@pytest.mark.parametrize("step_mode", ["percent", "RELATIVE", "", None])
def test_invalid_step_mode_rejected(step_mode):
    expect_error("invalid_step_mode", "step_mode", step_mode=step_mode)


def test_min_greater_than_max_rejected():
    expect_error("min_greater_than_max", "min", min=200, max=100, default=150)


@pytest.mark.parametrize("default", [2, 401])
def test_default_out_of_range_rejected(default):
    expect_error("default_out_of_range", "default", default=default)


@pytest.mark.parametrize("step", [0, -1])
def test_int_step_not_positive_rejected(step):
    expect_error("step_not_positive", "step", step=step)


@pytest.mark.parametrize("step", [0.0, -0.5])
def test_float_step_not_positive_rejected(step):
    expect_error(
        "step_not_positive",
        "step",
        type="float",
        min=0.0,
        max=10.0,
        default=1.0,
        step=step,
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("min", float("nan")),
        ("max", float("inf")),
        ("default", float("-inf")),
        ("step", float("inf")),
    ],
)
def test_non_finite_rejected(field, value):
    overrides = {
        "type": "float",
        "min": 0.0,
        "max": 10.0,
        "default": 1.0,
        "step": 0.5,
        field: value,
    }
    expect_error("not_finite", field, **overrides)


@pytest.mark.parametrize("field", ["min", "max", "default", "step"])
@pytest.mark.parametrize("value", [True, False])
def test_bool_rejected_as_number(field, value):
    expect_error("boolean_value", field, **{field: value})


@pytest.mark.parametrize("field", ["min", "max", "default", "step"])
@pytest.mark.parametrize("value", [2.5, 3.0])
def test_float_rejected_in_int_param(field, value):
    expect_error("not_integer", field, **{field: value})


@pytest.mark.parametrize(
    "field,value",
    [("min", "3"), ("max", []), ("default", []), ("step", {})],
)
def test_wrong_type_rejected(field, value):
    expect_error("wrong_type", field, **{field: value})


@pytest.mark.parametrize(
    "field,value",
    [("min", "3"), ("max", []), ("default", []), ("step", {})],
)
def test_wrong_type_rejected_for_float_param(field, value):
    overrides = {
        "type": "float",
        "min": 0.0,
        "max": 10.0,
        "default": 1.0,
        "step": 0.5,
        field: value,
    }
    expect_error("wrong_type", field, **overrides)


def test_relative_step_of_int_param_may_be_fractional():
    assert param(step=2.5, step_mode="relative").step == 2.5
    expect_error("not_integer", "step", step=2.5, step_mode="fixed")
