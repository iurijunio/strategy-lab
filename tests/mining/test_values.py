from decimal import Decimal

import pytest

from strategy_lab.config.ranges import BareRange, FullRange
from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.values import FLOAT_UNIT, MAX_VALUES, range_values


def bare(from_, to, step):
    return BareRange.model_validate({"from": from_, "to": to, "step": step})


def full(from_, to, step, test_zero=False):
    return FullRange.model_validate(
        {"from": from_, "to": to, "step": step, "test_zero": test_zero}
    )


def test_fixed_step_includes_end_not_reached_by_step():
    assert range_values(bare(5, 100, 30), Decimal(1)) == [5, 35, 65, 95, 100]


def test_fixed_step_from_equal_to_gives_single_value():
    assert range_values(bare(7, 7, 2), Decimal(1)) == [7]


def test_fixed_step_larger_than_range_gives_from_and_to():
    assert range_values(bare(2, 5, 10), Decimal(1)) == [2, 5]


def test_fixed_decimal_step_has_no_float_drift():
    assert range_values(bare(0.1, 0.5, 0.1), FLOAT_UNIT) == [
        0.1,
        0.2,
        0.3,
        0.4,
        0.5,
    ]


def test_relative_int_step_never_sticks_at_one():
    assert range_values(bare(1, 5, "10%"), Decimal(1)) == [1, 2, 3, 4, 5]


def test_relative_tiny_percentage_advances_one_unit():
    assert range_values(bare(1, 5, "0.0001%"), Decimal(1)) == [1, 2, 3, 4, 5]


def test_relative_stop_points_list_is_exact():
    values = range_values(bare(100, 1400, "25%"), Decimal(5))
    assert values == [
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


def test_relative_fractional_tick_rounds_half_up():
    values = range_values(bare(1, 3, "25%"), Decimal("0.25"))
    assert values == [1.0, 1.25, 1.5, 2.0, 2.5, 3.0]


def test_relative_end_is_always_included_without_overshoot():
    values = range_values(bare(100, 150, "25%"), Decimal(5))
    assert values == [100, 125, 150]


def test_test_zero_puts_zero_first_once():
    values = range_values(full(5, 20, "10%", True), Decimal(1))
    assert values[0] == 0
    assert values.count(0) == 1
    assert values[1:] == sorted(set(values[1:]))


def test_test_zero_keeps_existing_zero_without_repeat():
    assert range_values(full(0, 3, 1, True), Decimal(1)) == [0, 1, 2, 3]


def test_target_multiple_fixed_step_gives_twelve_values():
    values = range_values(bare(0.5, 6.0, 0.5), FLOAT_UNIT)
    assert len(values) == 12
    assert values == [
        0.5,
        1.0,
        1.5,
        2.0,
        2.5,
        3.0,
        3.5,
        4.0,
        4.5,
        5.0,
        5.5,
        6.0,
    ]


def test_stop_percent_range_ends_exactly_and_ascends():
    values = range_values(bare(0.08, 1.0, "25%"), FLOAT_UNIT)
    assert values[0] == 0.08
    assert values[-1] == 1.0
    assert len(values) == 13
    assert values == sorted(set(values))


def test_small_fixed_step_refused_with_file_field_and_hint():
    with pytest.raises(SlabError) as info:
        range_values(
            bare(0, 20000, 1),
            Decimal(1),
            file="configs/strategies/alpha.json",
            field="instruments.win.p1.default.step",
        )
    error = info.value
    assert error.code == "config_invalid_value"
    assert error.file == "configs/strategies/alpha.json"
    assert error.field == "instruments.win.p1.default.step"
    assert str(MAX_VALUES) in error.message
    assert "step" in error.hint.lower()


@pytest.mark.parametrize("step", [1e-9, 1e-30, 1e-300])
def test_tiny_fixed_step_refused_above_limit(step):
    with pytest.raises(SlabError) as info:
        range_values(
            bare(0.5, 6.0, step), FLOAT_UNIT, file="x", field="target_multiple.step"
        )
    assert info.value.code == "config_invalid_value"
    assert info.value.field == "target_multiple.step"


def test_huge_relative_step_gives_from_and_to():
    item = bare(10**12, 10**15, "9000000000000000000%")
    assert range_values(item, Decimal(1)) == [10**12, 10**15]


def test_tiny_relative_step_refused_above_limit():
    with pytest.raises(SlabError) as info:
        range_values(
            bare(0.01, 100, "0.0001%"),
            FLOAT_UNIT,
            file="configs/search.json",
            field="stop_percent.step",
        )
    error = info.value
    assert error.code == "config_invalid_value"
    assert error.file == "configs/search.json"
    assert error.field == "stop_percent.step"
    assert str(MAX_VALUES) in error.message
    assert "step" in error.hint.lower()
