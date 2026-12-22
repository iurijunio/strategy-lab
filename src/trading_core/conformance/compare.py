import math
from dataclasses import dataclass

import numpy as np

from trading_core.conformance.render import TIMESTAMP_FIELDS, render_comparison
from trading_core.contracts.trades import Trade, Trades

DEFAULT_MONEY_TOLERANCE = 0.000001
EXACT_FIELDS = (
    "entry_ts",
    "exit_ts",
    "side",
    "entry_price",
    "exit_price",
    "contracts",
    "exit_reason",
    "mae",
    "mfe",
    "stop_price",
    "target_price",
)
MONEY_FIELDS = ("gross", "costs", "net")


@dataclass(frozen=True, slots=True)
class FieldDifference:
    field: str
    expected: object
    actual: object


@dataclass(frozen=True, slots=True)
class TradeContext:
    expected_before: Trade | None
    expected_after: Trade | None
    actual_before: Trade | None
    actual_after: Trade | None


@dataclass(frozen=True, slots=True)
class Comparison:
    equal: bool
    kind: str | None
    index: int | None
    differences: tuple[FieldDifference, ...]
    context: TradeContext | None

    def render(self) -> str:
        return render_comparison(self)

    def __str__(self) -> str:
        return self.render()


def compare_trades(
    expected: Trades,
    actual: Trades,
    *,
    expected_ambiguous_total: int | None = None,
    money_tolerance: float = DEFAULT_MONEY_TOLERANCE,
    compare_ambiguous_per_trade: bool = False,
    unique_groups: bool = True,
) -> Comparison:
    if not math.isfinite(money_tolerance) or money_tolerance < 0:
        raise ValueError("money_tolerance must be finite and non-negative")
    shared = min(len(expected), len(actual))
    for index in range(shared):
        differences = _trade_differences(
            expected, actual, index, money_tolerance, compare_ambiguous_per_trade
        )
        if differences:
            return _difference("trade", index, differences, expected, actual)
    if len(actual) < len(expected):
        index = len(actual)
        return Comparison(
            equal=False,
            kind="missing",
            index=index,
            differences=(FieldDifference("trade", expected.record(index), None),),
            context=_context(expected, actual, index),
        )
    if len(actual) > len(expected):
        index = len(expected)
        return Comparison(
            equal=False,
            kind="extra",
            index=index,
            differences=(FieldDifference("trade", None, actual.record(index)),),
            context=_context(expected, actual, index),
        )
    totals = _money_total_differences(expected, actual, money_tolerance)
    if totals:
        return Comparison(
            equal=False,
            kind="money_total",
            index=None,
            differences=totals,
            context=None,
        )
    if expected.overflow != actual.overflow:
        return Comparison(
            equal=False,
            kind="overflow",
            index=None,
            differences=(
                FieldDifference("overflow", expected.overflow, actual.overflow),
            ),
            context=None,
        )
    if expected_ambiguous_total is not None:
        actual_total = int(np.count_nonzero(actual.ambiguous))
        if expected_ambiguous_total != actual_total:
            return Comparison(
                equal=False,
                kind="ambiguous_total",
                index=None,
                differences=(
                    FieldDifference(
                        "ambiguous_total", expected_ambiguous_total, actual_total
                    ),
                ),
                context=None,
            )
    if unique_groups:
        seen: set[int] = set()
        for index in range(len(actual)):
            value = int(actual.group_id[index])
            if value in seen:
                return _difference(
                    "group_id",
                    index,
                    (FieldDifference("group_id", "unique", value),),
                    expected,
                    actual,
                )
            seen.add(value)
    return Comparison(
        equal=True,
        kind=None,
        index=None,
        differences=(),
        context=None,
    )


def _difference(
    kind: str,
    index: int,
    differences: tuple[FieldDifference, ...],
    expected: Trades,
    actual: Trades,
) -> Comparison:
    return Comparison(
        equal=False,
        kind=kind,
        index=index,
        differences=differences,
        context=_context(expected, actual, index),
    )


def _trade_differences(
    expected: Trades,
    actual: Trades,
    index: int,
    tolerance: float,
    compare_ambiguous: bool,
) -> tuple[FieldDifference, ...]:
    differences: list[FieldDifference] = []
    for name in EXACT_FIELDS:
        left = _exact_value(expected, name, index)
        right = _exact_value(actual, name, index)
        if left != right:
            differences.append(FieldDifference(name, left, right))
    for name in MONEY_FIELDS:
        left = float(getattr(expected, name)[index])
        right = float(getattr(actual, name)[index])
        if not _money_equal(left, right, tolerance):
            differences.append(FieldDifference(name, left, right))
    if compare_ambiguous:
        left = bool(expected.ambiguous[index])
        right = bool(actual.ambiguous[index])
        if left != right:
            differences.append(FieldDifference("ambiguous", left, right))
    return tuple(differences)


def _exact_value(trades: Trades, name: str, index: int):
    column = getattr(trades, name)
    if name in TIMESTAMP_FIELDS:
        return column[index]
    return int(column[index])


def _money_equal(left: float, right: float, tolerance: float) -> bool:
    if not math.isfinite(left) or not math.isfinite(right):
        return False
    return abs(left - right) <= tolerance


def _money_total_differences(
    expected: Trades, actual: Trades, tolerance: float
) -> tuple[FieldDifference, ...]:
    differences: list[FieldDifference] = []
    for name in MONEY_FIELDS:
        left = float(np.sum(getattr(expected, name), dtype=np.float64))
        right = float(np.sum(getattr(actual, name), dtype=np.float64))
        if not _money_equal(left, right, tolerance):
            differences.append(FieldDifference(f"{name}_total", left, right))
    return tuple(differences)


def _context(expected: Trades, actual: Trades, index: int) -> TradeContext:
    return TradeContext(
        expected_before=_record(expected, index - 1),
        expected_after=_record(expected, index + 1),
        actual_before=_record(actual, index - 1),
        actual_after=_record(actual, index + 1),
    )


def _record(trades: Trades, index: int) -> Trade | None:
    if index < 0 or index >= len(trades):
        return None
    return trades.record(index)
