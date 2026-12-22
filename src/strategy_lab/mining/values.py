from decimal import Decimal, ROUND_HALF_UP

from strategy_lab.config.ranges import RangeBase
from strategy_lab.errors import SlabError

MAX_VALUES = 10_000
FLOAT_UNIT = Decimal("0.000001")

Number = int | float


def _invalid(file: str | None, field: str | None, message: str, hint: str) -> SlabError:
    return SlabError(
        "config_invalid_value",
        message,
        hint,
        file=file,
        field=field,
    )


def _too_many(file: str | None, field: str | None) -> SlabError:
    location = f" in '{file}'" if file is not None else ""
    label = field if field is not None else "range"
    return _invalid(
        file,
        field,
        f"Invalid value for field '{label}'{location}: range produces more than "
        f"{MAX_VALUES} values.",
        f"Increase step or narrow from and to so the range has at most {MAX_VALUES} values.",
    )


def _round_to_unit(value: Decimal, unit: Decimal) -> Decimal:
    steps = (value / unit).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return steps * unit


def _to_number(value: Decimal, unit: Decimal) -> Number:
    if unit == unit.to_integral_value():
        return int(value)
    return float(value)


def _fixed_values(
    start: Decimal,
    end: Decimal,
    step: Decimal,
    unit: Decimal,
    file: str | None,
    field: str | None,
) -> list[Number]:
    if (end - start) / step > MAX_VALUES:
        raise _too_many(file, field)
    steps = int((end - start) // step)
    last = start + steps * step
    count = steps + 1 + (1 if last < end else 0)
    if count > MAX_VALUES:
        raise _too_many(file, field)
    values = [start + step * index for index in range(steps + 1)]
    if last < end:
        values.append(end)
    return [_to_number(value, unit) for value in values]


def _relative_values(
    start: Decimal,
    end: Decimal,
    percent: Decimal,
    unit: Decimal,
    file: str | None,
    field: str | None,
) -> list[Number]:
    factor = Decimal(1) + percent / Decimal(100)
    raw = [start]
    current = start
    while current * factor < end:
        following = _round_to_unit(current * factor, unit)
        if following <= current:
            following = current + unit
        if following > end:
            break
        if len(raw) >= MAX_VALUES:
            raise _too_many(file, field)
        raw.append(following)
        current = following
    if raw[-1] < end:
        if len(raw) >= MAX_VALUES:
            raise _too_many(file, field)
        raw.append(end)
    return [_to_number(value, unit) for value in raw]


def range_values(
    item: RangeBase,
    unit: Decimal,
    *,
    file: str | None = None,
    field: str | None = None,
) -> list[Number]:
    unit = Decimal(unit)
    start = Decimal(str(item.from_))
    end = Decimal(str(item.to))
    if isinstance(item.step, str):
        percent = Decimal(item.step[:-1])
        values = _relative_values(start, end, percent, unit, file, field)
    else:
        step = Decimal(str(item.step))
        values = _fixed_values(start, end, step, unit, file, field)
    if getattr(item, "test_zero", False):
        values = [value for value in values if value != 0]
        values.insert(0, 0)
    return values
