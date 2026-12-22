import math
from dataclasses import dataclass

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import check_number
from trading_core.contracts.strategy import Strategy
from trading_core.engine.levels import (
    INT64_MAX,
    check_int64,
    check_product,
    points_level,
)
from trading_core.instruments.model import Instrument

DIRECTIONS = ("both", "long", "short")
EXIT_MODES = ("opposite_signal", "no_signal_exit", "reverse", "own_exit")
DAY_MINUTES = 1440
MIN_WEEKDAY = 1
MAX_WEEKDAY = 7


def _choice(value, allowed, field):
    if not isinstance(value, str):
        raise ContractError("wrong_type", "must be a string", field=field)
    if value not in allowed:
        raise ContractError(
            "unknown_value",
            f"must be one of {', '.join(allowed)}",
            field=field,
        )
    return value


def _weekdays(value):
    if isinstance(value, (str, bytes)):
        raise ContractError(
            "wrong_type",
            "weekdays must be a sequence of integers",
            field="weekdays",
        )
    try:
        items = tuple(value)
    except TypeError:
        raise ContractError(
            "wrong_type",
            "weekdays must be a sequence of integers",
            field="weekdays",
        ) from None
    if not items:
        raise ContractError(
            "empty_weekdays", "weekdays must not be empty", field="weekdays"
        )
    seen = set()
    days = []
    for item in items:
        check_number(item, "int", "weekdays")
        if item < MIN_WEEKDAY or item > MAX_WEEKDAY:
            raise ContractError(
                "out_of_range",
                f"weekday must be between {MIN_WEEKDAY} and {MAX_WEEKDAY}",
                field="weekdays",
            )
        if item in seen:
            raise ContractError(
                "duplicate_weekday",
                "weekdays must not repeat",
                field="weekdays",
            )
        seen.add(item)
        days.append(item)
    return tuple(sorted(days))


def _minute(value, field):
    check_number(value, "int", field)
    if value < 0 or value >= DAY_MINUTES:
        raise ContractError(
            "out_of_range",
            f"must be between 0 and {DAY_MINUTES - 1}",
            field=field,
        )
    return value


def _positive(value, field):
    check_number(value, "int", field)
    if value < 1:
        raise ContractError("out_of_range", "must be at least 1", field=field)
    return check_int64(value, field)


def _not_negative(value, field):
    check_number(value, "int", field)
    if value < 0:
        raise ContractError("out_of_range", "must be zero or more", field=field)
    return check_int64(value, field)


def _stop_points(value):
    if value is None:
        return None
    check_number(value, "float", "stop_points")
    if value <= 0:
        raise ContractError(
            "stop_not_positive",
            "stop must be greater than zero",
            field="stop_points",
        )
    if value > INT64_MAX:
        raise ContractError(
            "out_of_range",
            "stop_points must fit in a signed 64-bit integer",
            field="stop_points",
        )
    return int(value) if value == int(value) else float(value)


def _finite_float(value, field):
    try:
        result = float(value)
    except OverflowError:
        raise ContractError(
            "out_of_range", f"{field} must fit in a finite float", field=field
        ) from None
    if not math.isfinite(result):
        raise ContractError("not_finite", "must be finite", field=field)
    return result


def _stop_percent(value):
    if value is None:
        return None
    check_number(value, "float", "stop_percent")
    if value <= 0:
        raise ContractError(
            "stop_not_positive",
            "stop must be greater than zero",
            field="stop_percent",
        )
    return _finite_float(value, "stop_percent")


def _target_multiple(value):
    if value is None:
        return None
    check_number(value, "float", "target_multiple")
    if value <= 0:
        raise ContractError(
            "target_not_positive",
            "target_multiple must be greater than zero",
            field="target_multiple",
        )
    return _finite_float(value, "target_multiple")


@dataclass(frozen=True, slots=True, init=False)
class Rules:
    direction: str
    weekdays: tuple[int, ...]
    entry_start: int
    entry_end: int
    forced_close: int
    contracts: int
    exit_mode: str
    stop_points: int | float | None
    stop_percent: float | None
    target_multiple: float | None
    slippage_ticks: int
    capacity: int

    def __init__(
        self,
        *,
        direction: str,
        weekdays,
        entry_start: int,
        entry_end: int,
        forced_close: int,
        contracts: int,
        exit_mode: str,
        slippage_ticks: int,
        capacity: int,
        stop_points: int | float | None = None,
        stop_percent: float | None = None,
        target_multiple: float | None = None,
        **extra: object,
    ) -> None:
        for name in extra:
            raise ContractError("unknown_value", "unknown rule", field=name)
        direction = _choice(direction, DIRECTIONS, "direction")
        exit_mode = _choice(exit_mode, EXIT_MODES, "exit_mode")
        weekdays = _weekdays(weekdays)
        entry_start = _minute(entry_start, "entry_start")
        entry_end = _minute(entry_end, "entry_end")
        forced_close = _minute(forced_close, "forced_close")
        if entry_end < entry_start:
            raise ContractError(
                "end_before_start",
                "entry_end must not be before entry_start",
                field="entry_end",
            )
        if forced_close < entry_end:
            raise ContractError(
                "close_before_end",
                "forced_close must not be before entry_end",
                field="forced_close",
            )
        contracts = _positive(contracts, "contracts")
        capacity = _positive(capacity, "capacity")
        slippage_ticks = _not_negative(slippage_ticks, "slippage_ticks")
        stop_points = _stop_points(stop_points)
        stop_percent = _stop_percent(stop_percent)
        target_multiple = _target_multiple(target_multiple)
        if stop_points is not None and stop_percent is not None:
            raise ContractError(
                "multiple_stops",
                "stop_points and stop_percent cannot both be set",
                field="stop_points",
            )
        if target_multiple is not None and stop_points is None and stop_percent is None:
            raise ContractError(
                "target_without_stop",
                "target_multiple requires a stop",
                field="target_multiple",
            )
        if exit_mode == "reverse" and direction != "both":
            raise ContractError(
                "reverse_requires_both",
                "reverse requires direction 'both'",
                field="exit_mode",
            )
        object.__setattr__(self, "direction", direction)
        object.__setattr__(self, "weekdays", weekdays)
        object.__setattr__(self, "entry_start", entry_start)
        object.__setattr__(self, "entry_end", entry_end)
        object.__setattr__(self, "forced_close", forced_close)
        object.__setattr__(self, "contracts", contracts)
        object.__setattr__(self, "exit_mode", exit_mode)
        object.__setattr__(self, "stop_points", stop_points)
        object.__setattr__(self, "stop_percent", stop_percent)
        object.__setattr__(self, "target_multiple", target_multiple)
        object.__setattr__(self, "slippage_ticks", slippage_ticks)
        object.__setattr__(self, "capacity", capacity)


def check_instrument(rules: Rules, instrument: Instrument) -> None:
    tick = instrument.tick_in_stored_units
    if rules.stop_points is not None:
        if points_level(rules.stop_points, instrument.price_scale) % tick != 0:
            raise ContractError(
                "stop_not_on_tick",
                f"stop_points must be a multiple of the instrument tick ({tick} stored units)",
                field="stop_points",
            )
    check_product(rules.slippage_ticks, tick, "slippage_ticks")


def check_strategy(rules: Rules, strategy: Strategy) -> None:
    if rules.exit_mode == "own_exit" and not strategy.own_exit:
        raise ContractError(
            "own_exit_not_declared",
            "exit_mode 'own_exit' requires a strategy with own_exit",
            strategy=strategy.name,
            field="exit_mode",
        )
