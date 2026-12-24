import pytest

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy
from trading_core.contracts.values import resolve_values


def declaration():
    return Strategy(
        name="sample_breakout",
        label="Rompimento de amostra",
        params=(
            ParamSpec(
                name="period",
                label="Período",
                kind="signal",
                type="int",
                min=3,
                max=400,
                default=20,
                step=5,
                step_mode="fixed",
            ),
            ParamSpec(
                name="width",
                label="Largura",
                kind="signal",
                type="float",
                min=0.0,
                max=10.0,
                default=0.0,
                step=0.5,
                step_mode="fixed",
            ),
        ),
        warmup=lambda values: values["period"],
        signal=lambda *args: args,
    )


def unbounded_declaration():
    return Strategy(
        name="sample_unbounded",
        label="Rompimento sem teto",
        params=(
            ParamSpec(
                name="period",
                label="Período",
                kind="signal",
                type="int",
                min=1,
                max=None,
                default=1,
                step=1,
                step_mode="fixed",
            ),
            ParamSpec(
                name="width",
                label="Largura",
                kind="signal",
                type="float",
                min=0.0,
                max=None,
                default=0.0,
                step=0.5,
                step_mode="fixed",
            ),
        ),
        warmup=lambda values: values["period"],
        signal=lambda *args: args,
    )


def expect_value_error(reason, field, values):
    with pytest.raises(ContractError) as exc:
        resolve_values(declaration(), values)
    error = exc.value
    assert error.reason == reason
    assert error.field == field
    assert error.strategy == "sample_breakout"
    return error


def test_values_returned_in_declared_order():
    result = resolve_values(declaration(), {"width": 1.25, "period": 7})
    assert result == (7, 1.25)
    assert type(result[0]) is int
    assert type(result[1]) is float


def test_values_do_not_need_step_grid():
    result = resolve_values(declaration(), {"period": 7, "width": 0.3})
    assert result == (7, 0.3)


def test_int_for_float_param_becomes_float():
    result = resolve_values(declaration(), {"period": 5, "width": 2})
    assert result == (5, 2.0)
    assert type(result[1]) is float


def test_boundary_values_accepted():
    assert resolve_values(declaration(), {"period": 3, "width": 0.0}) == (3, 0.0)
    assert resolve_values(declaration(), {"period": 400, "width": 10.0}) == (400, 10.0)


@pytest.mark.parametrize(
    "values",
    [
        {"period": "5", "width": 1.0},
        {"period": 5, "width": "1.5"},
        {"period": 5, "width": None},
        {"period": None, "width": 1.0},
    ],
)
def test_wrong_type_rejected(values):
    field = (
        "period"
        if values["period"] is None or isinstance(values["period"], str)
        else "width"
    )
    expect_value_error("wrong_type", field, values)


@pytest.mark.parametrize("value", [5.5, 5.0])
def test_float_rejected_for_int_param(value):
    expect_value_error("not_integer", "period", {"period": value, "width": 1.0})


@pytest.mark.parametrize("value", [True, False])
def test_bool_rejected_as_number(value):
    expect_value_error("boolean_value", "period", {"period": value, "width": 1.0})
    expect_value_error("boolean_value", "width", {"period": 5, "width": value})


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_rejected(value):
    expect_value_error("not_finite", "width", {"period": 5, "width": value})


@pytest.mark.parametrize(
    "field,values",
    [
        ("period", {"period": 2, "width": 1.0}),
        ("period", {"period": 401, "width": 1.0}),
        ("width", {"period": 5, "width": -0.01}),
        ("width", {"period": 5, "width": 10.01}),
    ],
)
def test_out_of_range_rejected(field, values):
    expect_value_error("out_of_range", field, values)


def test_missing_value_rejected():
    expect_value_error("missing_value", "width", {"period": 5})
    expect_value_error("missing_value", "period", {})


def test_unknown_value_rejected():
    expect_value_error(
        "unknown_value",
        "extra",
        {"period": 5, "width": 1.0, "extra": 1},
    )


def test_non_mapping_rejected():
    with pytest.raises(ContractError) as exc:
        resolve_values(declaration(), [("period", 5), ("width", 1.0)])
    assert exc.value.reason == "invalid_values"
    assert exc.value.field is None
    assert exc.value.strategy == "sample_breakout"


def test_no_maximum_accepts_values_above_old_ceiling():
    result = resolve_values(
        unbounded_declaration(), {"period": 1000000, "width": 1e300}
    )
    assert result == (1000000, 1e300)
    assert type(result[1]) is float


def test_no_maximum_accepts_int64_maximum():
    result = resolve_values(
        unbounded_declaration(), {"period": (1 << 63) - 1, "width": 0.0}
    )
    assert result[0] == (1 << 63) - 1


def _expect_unbounded_error(reason, field, values):
    with pytest.raises(ContractError) as exc:
        resolve_values(unbounded_declaration(), values)
    error = exc.value
    assert error.reason == reason
    assert error.field == field
    assert error.strategy == "sample_unbounded"
    return error


def test_no_maximum_still_enforces_minimum_and_finite():
    _expect_unbounded_error("out_of_range", "period", {"period": 0, "width": 1.0})
    _expect_unbounded_error("out_of_range", "width", {"period": 1, "width": -0.1})
    _expect_unbounded_error("not_finite", "width", {"period": 1, "width": float("inf")})


def test_int_value_above_int64_rejected_as_out_of_range():
    assert _expect_unbounded_error(
        "out_of_range", "period", {"period": (1 << 63) - 1 + 1, "width": 0.0}
    )
