import math
import re
from collections.abc import Mapping
from datetime import date
from typing import Any

SUMMARY_COLUMNS = (
    "end_reason",
    "tests",
    "discarded_tests",
    "tests_with_good_region",
    "good_region_count",
    "stored_region_count",
    "lines",
    "lines_to_scan",
    "elapsed_seconds",
    "last_find_test",
    "regions_evaluated",
    "tests_without_acceptable_region",
    "sharpe_count",
    "sharpe_mean",
    "sharpe_variance",
    "sharpe_best",
    "find_count",
)
FLOAT_COLUMNS = frozenset(
    {"elapsed_seconds", "sharpe_mean", "sharpe_variance", "sharpe_best"}
)
SHARPE_COLUMNS = ("sharpe_mean", "sharpe_variance", "sharpe_best")
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
MISSING = object()


def validate_attempt_date(value: Any) -> str:
    if not isinstance(value, str) or DATE_PATTERN.fullmatch(value) is None:
        raise ValueError(f"Invalid value for 'attempt_date': {value!r}")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"Invalid value for 'attempt_date': {value!r}") from None
    return value


def validate_progress_value(column: str, value: Any) -> int:
    return _validate_int(column, value, non_negative=True)


def validate_summary(
    summary: Mapping[str, Any],
) -> tuple[str, dict[str, Any]]:
    round_key = summary.get("round_key")
    if not isinstance(round_key, str) or not round_key:
        raise ValueError(f"Invalid value for 'round_key': {round_key!r}")
    values: dict[str, Any] = {}
    for column in SUMMARY_COLUMNS:
        if column in SHARPE_COLUMNS:
            continue
        if column == "find_count":
            values[column] = (
                _validate_int(column, summary[column], non_negative=True)
                if column in summary
                else MISSING
            )
        elif column == "end_reason":
            value = summary.get(column)
            if not isinstance(value, str):
                raise ValueError(f"Invalid value for '{column}': {value!r}")
            values[column] = value
        elif column == "last_find_test":
            values[column] = _validate_int(
                column,
                summary.get(column),
                required=False,
                non_negative=True,
            )
        elif column in FLOAT_COLUMNS:
            values[column] = _validate_float(
                column,
                summary.get(column),
                non_negative=column == "elapsed_seconds",
            )
        else:
            values[column] = _validate_int(
                column,
                summary.get(column),
                non_negative=True,
            )
    for column in SHARPE_COLUMNS:
        values[column] = _validate_float(
            column,
            summary.get(column),
            required=values["sharpe_count"] != 0,
        )
    return round_key, values


def _validate_int(
    column: str,
    value: Any,
    *,
    required: bool = True,
    non_negative: bool = False,
) -> int | None:
    if value is None:
        if required:
            raise ValueError(f"Invalid value for '{column}': None")
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Invalid value for '{column}': {value!r}")
    if non_negative and value < 0:
        raise ValueError(f"Invalid value for '{column}': {value!r}")
    return int(value)


def _validate_float(
    column: str,
    value: Any,
    *,
    required: bool = True,
    non_negative: bool = False,
) -> float | None:
    if value is None:
        if required:
            raise ValueError(f"Invalid value for '{column}': None")
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Invalid value for '{column}': {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"Invalid value for '{column}': {value!r}")
    if non_negative and number < 0:
        raise ValueError(f"Invalid value for '{column}': {value!r}")
    return number
