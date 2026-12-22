import pytest

from trading_core.conformance.compare import FieldDifference, compare_trades
from trading_core.contracts.trades import ExitReason


@pytest.mark.parametrize(
    "field,index,value",
    [
        ("entry_ts", 0, "2026-01-05T09:01:00"),
        ("exit_ts", 0, "2026-01-05T09:06:00"),
        ("side", 0, -1),
        ("entry_price", 1, 2001),
        ("exit_price", 1, 1989),
        ("contracts", 0, 3),
        ("exit_reason", 2, int(ExitReason.TARGET)),
        ("mae", 1, -13),
        ("mfe", 2, 9),
        ("stop_price", 2, 1490),
        ("target_price", 1, 2010),
    ],
)
def test_exact_field_difference(sample, field, index, value):
    expected = sample.make()
    actual = sample.change(field, index, value)
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "trade"
    assert result.index == index
    assert sample.fields(result) == [field]
    difference = result.differences[0]
    assert difference.expected == getattr(expected, field)[index]
    assert difference.actual == getattr(actual, field)[index]


@pytest.mark.parametrize("field", ["gross", "costs", "net"])
def test_money_field_difference(sample, field):
    expected = sample.make()
    actual = sample.change(field, 1, sample.base[field][1] + 0.5)
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "trade"
    assert result.index == 1
    assert sample.fields(result) == [field]
    assert result.differences[0].expected == sample.base[field][1]
    assert result.differences[0].actual == sample.base[field][1] + 0.5


@pytest.mark.parametrize(
    "tolerance", [-0.000001, float("nan"), float("inf"), -float("inf")]
)
def test_invalid_money_tolerance_is_refused(sample, tolerance):
    with pytest.raises(ValueError):
        compare_trades(sample.make(), sample.make(), money_tolerance=tolerance)


def test_money_inside_default_tolerance_is_equal(sample):
    expected = sample.make()
    actual = sample.change("gross", 0, sample.base["gross"][0] + 5e-7)
    result = compare_trades(expected, actual)
    assert result.equal is True


def test_money_exactly_on_tolerance_is_equal(sample):
    expected = sample.make()
    actual = sample.change("gross", 0, sample.base["gross"][0] + 0.5)
    result = compare_trades(expected, actual, money_tolerance=0.5)
    assert result.equal is True


def test_money_just_outside_tolerance_differs(sample):
    expected = sample.make()
    actual = sample.change("gross", 0, sample.base["gross"][0] + 0.50001)
    result = compare_trades(expected, actual, money_tolerance=0.5)
    assert result.equal is False
    assert result.kind == "trade"
    assert result.index == 0
    assert sample.fields(result) == ["gross"]


def test_money_just_outside_default_tolerance_differs(sample):
    expected = sample.make()
    actual = sample.change("gross", 0, sample.base["gross"][0] + 2e-6)
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "trade"
    assert result.index == 0
    assert sample.fields(result) == ["gross"]


@pytest.mark.parametrize("field", ["gross", "costs", "net"])
def test_many_small_money_differences_fail_in_sum(sample, field):
    expected = sample.make()
    actual = sample.changes(
        (field, 0, sample.base[field][0] + 4e-7),
        (field, 1, sample.base[field][1] + 4e-7),
        (field, 2, sample.base[field][2] + 4e-7),
    )
    result = compare_trades(expected, actual)
    assert result.equal is False
    assert result.kind == "money_total"
    assert result.index is None
    assert sample.fields(result) == [f"{field}_total"]
    difference = result.differences[0]
    assert difference.expected == sum(sample.base[field])
    assert difference.actual > difference.expected
    assert difference.actual - difference.expected > 1e-6


@pytest.mark.parametrize(
    "expected_value,actual_value",
    [
        (float("nan"), float("nan")),
        (float("nan"), 20.0),
        (20.0, float("nan")),
        (float("inf"), float("inf")),
        (float("inf"), 20.0),
        (-float("inf"), 20.0),
    ],
)
def test_non_finite_money_always_differs(sample, expected_value, actual_value):
    expected_cols = sample.columns()
    expected_cols["gross"][0] = expected_value
    actual_cols = sample.columns()
    actual_cols["gross"][0] = actual_value
    result = compare_trades(
        sample.to_trades(expected_cols), sample.to_trades(actual_cols)
    )
    assert result.equal is False
    assert result.kind == "trade"
    assert result.index == 0
    assert sample.fields(result) == ["gross"]


def test_ambiguous_total_matches_marked_count(sample):
    actual = sample.change("ambiguous", 1, True)
    result = compare_trades(sample.make(), actual, expected_ambiguous_total=1)
    assert result.equal is True


def test_ambiguous_mark_ignored_per_trade_by_default(sample):
    expected = sample.make()
    actual = sample.change("ambiguous", 1, True)
    result = compare_trades(expected, actual, expected_ambiguous_total=1)
    assert result.equal is True


def test_wrong_ambiguous_total_differs(sample):
    actual = sample.change("ambiguous", 1, True)
    result = compare_trades(sample.make(), actual, expected_ambiguous_total=2)
    assert result.equal is False
    assert result.kind == "ambiguous_total"
    assert result.index is None
    assert result.differences == (FieldDifference("ambiguous_total", 2, 1),)
    assert result.context is None


def test_ambiguous_per_trade_checked_when_asked(sample):
    expected = sample.make()
    actual = sample.change("ambiguous", 1, True)
    result = compare_trades(
        expected,
        actual,
        expected_ambiguous_total=1,
        compare_ambiguous_per_trade=True,
    )
    assert result.equal is False
    assert result.kind == "trade"
    assert result.index == 1
    assert sample.fields(result) == ["ambiguous"]
    assert result.differences[0].expected is False
    assert result.differences[0].actual is True


def test_ambiguous_per_trade_equal_when_both_marked(sample):
    expected = sample.change("ambiguous", 1, True)
    actual = sample.change("ambiguous", 1, True)
    result = compare_trades(
        expected,
        actual,
        expected_ambiguous_total=1,
        compare_ambiguous_per_trade=True,
    )
    assert result.equal is True


@pytest.mark.parametrize(
    "expected_overflow,actual_overflow",
    [(False, True), (True, False), (True, True)],
)
def test_overflow_mark(sample, expected_overflow, actual_overflow):
    expected = sample.to_trades(sample.columns(), overflow=expected_overflow)
    actual = sample.to_trades(sample.columns(), overflow=actual_overflow)
    result = compare_trades(expected, actual)
    if expected_overflow == actual_overflow:
        assert result.equal is True
        return
    assert result.equal is False
    assert result.kind == "overflow"
    assert result.index is None
    assert result.differences == (
        FieldDifference("overflow", expected_overflow, actual_overflow),
    )
    assert result.context is None
