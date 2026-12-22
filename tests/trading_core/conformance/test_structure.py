from dataclasses import FrozenInstanceError

import pytest

from trading_core.conformance.compare import (
    Comparison,
    FieldDifference,
    TradeContext,
    compare_trades,
)


def test_equal_lists(sample):
    result = compare_trades(sample.make(), sample.make())
    assert isinstance(result, Comparison)
    assert result.equal is True
    assert result.kind is None
    assert result.index is None
    assert result.differences == ()
    assert result.context is None
    assert result.render() == "equal"


def test_empty_lists_are_equal(sample):
    result = compare_trades(sample.take(0), sample.take(0))
    assert result.equal is True
    assert result.kind is None
    assert result.render() == "equal"


def test_result_is_frozen(sample):
    result = compare_trades(sample.make(), sample.make())
    with pytest.raises(FrozenInstanceError):
        result.equal = False


def test_group_ids_are_not_compared_to_expected(sample):
    expected = sample.make()
    actual = sample.changes(
        ("group_id", 0, 100), ("group_id", 1, 200), ("group_id", 2, 300)
    )
    result = compare_trades(expected, actual)
    assert result.equal is True


def test_expected_duplicate_group_ids_do_not_matter(sample):
    expected = sample.changes(("group_id", 0, 7), ("group_id", 1, 7))
    actual = sample.make()
    result = compare_trades(expected, actual)
    assert result.equal is True


def test_actual_duplicate_group_id_differs(sample):
    expected = sample.make()
    actual = sample.changes(("group_id", 1, 7))
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "group_id"
    assert result.index == 1
    assert result.differences == (FieldDifference("group_id", "unique", 7),)
    assert result.context is not None


def test_duplicate_group_id_can_be_disabled(sample):
    expected = sample.make()
    actual = sample.changes(("group_id", 1, 7))
    result = compare_trades(expected, actual, unique_groups=False)
    assert result.equal is True


def test_empty_against_non_empty_is_extra(sample):
    expected = sample.take(0)
    actual = sample.make()
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "extra"
    assert result.index == 0
    assert result.differences == (FieldDifference("trade", None, actual.record(0)),)
    assert result.context == TradeContext(
        expected_before=None,
        expected_after=None,
        actual_before=None,
        actual_after=actual.record(1),
    )


def test_non_empty_against_empty_is_missing(sample):
    expected = sample.make()
    actual = sample.take(0)
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "missing"
    assert result.index == 0
    assert result.differences == (FieldDifference("trade", expected.record(0), None),)
    assert result.context == TradeContext(
        expected_before=None,
        expected_after=expected.record(1),
        actual_before=None,
        actual_after=None,
    )


def test_missing_trade_at_beginning(sample):
    expected = sample.make()
    actual = sample.take(2, offset=1)
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "trade"
    assert result.index == 0
    assert "entry_ts" in sample.fields(result)
    assert "exit_ts" in sample.fields(result)
    assert result.context == TradeContext(
        expected_before=None,
        expected_after=expected.record(1),
        actual_before=None,
        actual_after=actual.record(1),
    )


def test_missing_trade_in_middle(sample):
    expected = sample.make()
    actual = sample.pick(0, 2)
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "trade"
    assert result.index == 1
    assert "entry_ts" in sample.fields(result)
    assert result.context == TradeContext(
        expected_before=expected.record(0),
        expected_after=expected.record(2),
        actual_before=actual.record(0),
        actual_after=None,
    )


def test_missing_trade_at_end_is_reported(sample):
    expected = sample.make()
    actual = sample.take(2)
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "missing"
    assert result.index == 2
    assert result.differences == (FieldDifference("trade", expected.record(2), None),)
    assert result.context == TradeContext(
        expected_before=expected.record(1),
        expected_after=None,
        actual_before=actual.record(1),
        actual_after=None,
    )


def test_extra_trade_at_end_is_reported(sample):
    expected = sample.take(2)
    actual = sample.make()
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "extra"
    assert result.index == 2
    assert result.differences == (FieldDifference("trade", None, actual.record(2)),)
    assert result.context == TradeContext(
        expected_before=expected.record(1),
        expected_after=None,
        actual_before=actual.record(1),
        actual_after=None,
    )


def test_two_trades_swapped(sample):
    expected = sample.make()
    actual = sample.swap(0, 1)
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "trade"
    assert result.index == 0
    assert "entry_ts" in sample.fields(result)
    assert "side" in sample.fields(result)
    assert result.context == TradeContext(
        expected_before=None,
        expected_after=expected.record(1),
        actual_before=None,
        actual_after=actual.record(1),
    )


def test_several_fields_differ_at_once(sample):
    expected = sample.make()
    actual = sample.changes(
        ("entry_price", 1, 2001),
        ("exit_price", 1, 1989),
        ("gross", 1, -9.0),
        ("mae", 1, -13),
        ("mfe", 1, 3),
    )
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "trade"
    assert result.index == 1
    assert set(sample.fields(result)) == {
        "entry_price",
        "exit_price",
        "gross",
        "mae",
        "mfe",
    }
    values = {item.field: (item.expected, item.actual) for item in result.differences}
    assert values["entry_price"] == (2000, 2001)
    assert values["exit_price"] == (1990, 1989)
    assert values["gross"] == (-10.0, -9.0)
    assert values["mae"] == (-12, -13)
    assert values["mfe"] == (2, 3)
    assert result.context == TradeContext(
        expected_before=expected.record(0),
        expected_after=expected.record(2),
        actual_before=actual.record(0),
        actual_after=actual.record(2),
    )


def test_context_uses_neighbours_of_first_difference(sample):
    expected = sample.make()
    actual = sample.changes(("mae", 1, -13), ("mae", 2, -4))
    result = compare_trades(expected, actual)
    assert result.index == 1
    assert result.context == TradeContext(
        expected_before=expected.record(0),
        expected_after=expected.record(2),
        actual_before=actual.record(0),
        actual_after=actual.record(2),
    )
