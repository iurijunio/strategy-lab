import re
from typing import NoReturn

from strategy_lab.errors import SlabError

MAX_NUMBER = 2**63 - 1
_TIMEFRAME = re.compile(r"M([1-9][0-9]{0,3})")
_PERCENT = re.compile(r"[0-9]+(?:\.[0-9]+)?%")
_HINT_RANGE = "Use from and to within limits, with a positive fixed step or percentage text such as '10%'."


def invalid(file: str, field: str, message: str, hint: str) -> NoReturn:
    raise SlabError(
        "config_invalid_value",
        message,
        hint,
        file=file,
        field=field,
    )


def is_timeframe(value: object) -> bool:
    if not isinstance(value, str):
        return False
    match = _TIMEFRAME.fullmatch(value)
    if match is None:
        return False
    return 1 <= int(match.group(1)) <= 1440


def check_number(value: int | float, field: str, file: str) -> None:
    if not abs(value) <= MAX_NUMBER:
        invalid(
            file,
            field,
            f"Invalid value for field '{field}' in '{file}': number is too large.",
            f"Use a finite number up to {MAX_NUMBER}.",
        )


def check_range(
    item: object,
    path: str,
    file: str,
    *,
    param_type: str | None = None,
    minimum: int | float | None = None,
    maximum: int | float | None = None,
    min_from: int | float | None = None,
    min_to: int | float | None = None,
    tick_message: str | None = None,
    positive: bool = False,
) -> None:
    start = item.from_
    end = item.to
    check_number(start, f"{path}.from", file)
    check_number(end, f"{path}.to", file)
    if param_type == "int":
        if type(start) is not int:
            invalid(
                file,
                f"{path}.from",
                f"Invalid value for field '{path}.from' in '{file}': must be an integer.",
                "Use an integer value for this parameter.",
            )
        if type(end) is not int:
            invalid(
                file,
                f"{path}.to",
                f"Invalid value for field '{path}.to' in '{file}': must be an integer.",
                "Use an integer value for this parameter.",
            )
    if positive:
        if start <= 0:
            invalid(
                file,
                f"{path}.from",
                f"Invalid value for field '{path}.from' in '{file}': must be greater than zero.",
                _HINT_RANGE,
            )
        if end <= 0:
            invalid(
                file,
                f"{path}.to",
                f"Invalid value for field '{path}.to' in '{file}': must be greater than zero.",
                _HINT_RANGE,
            )
    if minimum is not None:
        if start < minimum:
            invalid(
                file,
                f"{path}.from",
                f"Invalid value for field '{path}.from' in '{file}': must be at least {minimum}.",
                f"Set from to at least the parameter minimum {minimum}.",
            )
        if end < minimum:
            invalid(
                file,
                f"{path}.to",
                f"Invalid value for field '{path}.to' in '{file}': must be at least {minimum}.",
                f"Set to to at least the parameter minimum {minimum}.",
            )
    if maximum is not None:
        if start > maximum:
            invalid(
                file,
                f"{path}.from",
                f"Invalid value for field '{path}.from' in '{file}': must be at most {maximum}.",
                f"Set from to at most the parameter maximum {maximum}.",
            )
        if end > maximum:
            invalid(
                file,
                f"{path}.to",
                f"Invalid value for field '{path}.to' in '{file}': must be at most {maximum}.",
                f"Set to to at most the parameter maximum {maximum}.",
            )
    if min_from is not None and start < min_from:
        invalid(
            file,
            f"{path}.from",
            f"Invalid value for field '{path}.from' in '{file}': {tick_message}.",
            "Use at least one tick in points.",
        )
    if min_to is not None and end < min_to:
        invalid(
            file,
            f"{path}.to",
            f"Invalid value for field '{path}.to' in '{file}': {tick_message}.",
            "Use at least one tick in points.",
        )
    if start > end:
        invalid(
            file,
            f"{path}.from",
            f"Invalid value for field '{path}.from' in '{file}': must not be greater than to.",
            "Set from less than or equal to to.",
        )
    step = item.step
    if isinstance(step, str):
        if _PERCENT.fullmatch(step) is None:
            invalid(
                file,
                f"{path}.step",
                f"Invalid value for field '{path}.step' in '{file}': must be percentage text like '10%'.",
                "Use a positive percentage such as '10%', or a positive number for a fixed step.",
            )
        check_number(float(step[:-1]), f"{path}.step", file)
        if float(step[:-1]) <= 0:
            invalid(
                file,
                f"{path}.step",
                f"Invalid value for field '{path}.step' in '{file}': must be greater than zero.",
                "Use a positive percentage such as '10%'.",
            )
        if start <= 0:
            invalid(
                file,
                f"{path}.from",
                f"Invalid value for field '{path}.from' in '{file}': must be above zero when step is relative.",
                "Use a positive from value or a fixed step.",
            )
    else:
        check_number(step, f"{path}.step", file)
        if param_type == "int" and type(step) is not int:
            invalid(
                file,
                f"{path}.step",
                f"Invalid value for field '{path}.step' in '{file}': must be an integer.",
                "Use an integer fixed step or percentage text.",
            )
        if step <= 0:
            invalid(
                file,
                f"{path}.step",
                f"Invalid value for field '{path}.step' in '{file}': must be greater than zero.",
                "Use a positive fixed step or percentage text.",
            )
    if getattr(item, "test_zero", False):
        if minimum is not None and minimum > 0:
            invalid(
                file,
                f"{path}.test_zero",
                f"Invalid value for field '{path}.test_zero' in '{file}': cannot test zero when the parameter minimum is above zero.",
                "Set test_zero to false or remove it.",
            )
