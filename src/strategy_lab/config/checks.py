from decimal import Decimal
import re

from strategy_lab.config.check_ranges import (
    check_number,
    check_range,
    invalid,
    is_timeframe,
)
from strategy_lab.config.check_strategy import check_strategy
from strategy_lab.config.instruments import is_instrument_config
from strategy_lab.config.strategies import is_strategy_config

INSTRUMENT_SEARCH_FIELDS = (
    "timeframes",
    "trading_days",
    "first_entry_time",
    "last_entry_time",
    "forced_close_time",
    "stop_points",
)
_TRADING_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
_DIRECTIONS = ("long", "short", "both")
_STOP_TYPES = ("points", "percent")
_TARGET_TYPES = ("stop_multiple",)


def pre_validate_config(name: str, data: dict, *, file: str) -> None:
    if not is_instrument_config(name):
        return
    present = [field for field in INSTRUMENT_SEARCH_FIELDS if field in data]
    if 0 < len(present) < len(INSTRUMENT_SEARCH_FIELDS):
        missing = next(field for field in INSTRUMENT_SEARCH_FIELDS if field not in data)
        invalid(
            file,
            missing,
            f"Missing field '{missing}' in '{file}'.",
            "Add every automatic search field together or remove all of them: "
            + ", ".join(INSTRUMENT_SEARCH_FIELDS)
            + ".",
        )


def post_validate_config(name: str, model: object, data: dict, *, file: str) -> None:
    for field, value in data.items():
        if isinstance(value, (int, float)):
            check_number(value, field, file)
    if is_instrument_config(name):
        _check_instrument(model, file)
    elif is_strategy_config(name):
        check_strategy(model, name, file)
    elif name == "search":
        _check_search(model, file)


def _check_instrument(model: object, file: str) -> None:
    timeframes = model.timeframes
    if timeframes is not None:
        _check_text_list(
            timeframes,
            "timeframes",
            is_timeframe,
            file,
            "M followed by minutes from 1 to 1440.",
        )
        if not timeframes:
            invalid(
                file,
                "timeframes",
                "Field 'timeframes' must not be empty.",
                "Add at least one timeframe.",
            )
    days = model.trading_days
    if days is not None:
        _check_text_list(
            days,
            "trading_days",
            lambda value: value in _TRADING_DAYS,
            file,
            ", ".join(_TRADING_DAYS) + ".",
        )
        if not days:
            invalid(
                file,
                "trading_days",
                "Field 'trading_days' must not be empty.",
                "Add at least one weekday.",
            )
    _check_time(model, "first_entry_time", file)
    _check_time(model, "last_entry_time", file)
    _check_time(model, "forced_close_time", file)
    if (
        model.first_entry_time is not None
        and model.last_entry_time is not None
        and model.last_entry_time <= model.first_entry_time
    ):
        invalid(
            file,
            "last_entry_time",
            f"Invalid value for field 'last_entry_time' in '{file}': must be later than first_entry_time.",
            "Set last_entry_time to a time after first_entry_time.",
        )
    if (
        model.last_entry_time is not None
        and model.forced_close_time is not None
        and model.forced_close_time < model.last_entry_time
    ):
        invalid(
            file,
            "forced_close_time",
            f"Invalid value for field 'forced_close_time' in '{file}': must not be earlier than last_entry_time.",
            "Set forced_close_time to last_entry_time or later.",
        )
    if model.stop_points is not None:
        if "default" not in model.stop_points:
            invalid(
                file,
                "stop_points.default",
                f"Missing default range in 'stop_points' in '{file}'.",
                "Add a default range with from, to and step.",
            )
        for slot, item in model.stop_points.items():
            path = f"stop_points.{slot}"
            if slot != "default" and not is_timeframe(slot):
                invalid(
                    file,
                    path,
                    f"Invalid timeframe '{slot}' in 'stop_points' in '{file}'.",
                    "Use M followed by minutes from 1 to 1440.",
                )
            check_range(
                item,
                path,
                file,
                min_from=model.tick_size,
                min_to=model.tick_size,
                tick_message="must be at least one tick",
            )
            tick = Decimal(str(model.tick_size))
            values = [("from", item.from_), ("to", item.to)]
            if not isinstance(item.step, str):
                values.append(("step", item.step))
            for bound, value in values:
                scaled = Decimal(str(value)) / tick
                if scaled != scaled.to_integral_value():
                    invalid(
                        file,
                        f"{path}.{bound}",
                        f"Invalid value for field '{path}.{bound}' in '{file}': "
                        f"must be a multiple of tick_size {model.tick_size}.",
                        f"Set {bound} to a multiple of tick_size {model.tick_size}.",
                    )


def _check_time(model: object, field: str, file: str) -> None:
    value = getattr(model, field)
    if value is not None and _TIME.fullmatch(value) is None:
        invalid(
            file,
            field,
            f"Invalid value for field '{field}' in '{file}': must use HH:MM format.",
            "Use a time such as HH:MM with hours from 00 to 23 and minutes from 00 to 59.",
        )


def _check_text_list(values, field, allowed, file, allowed_text) -> None:
    seen = set()
    for value in values:
        if not allowed(value):
            invalid(
                file,
                field,
                f"Invalid value '{value}' in field '{field}' in '{file}'.",
                f"Use {allowed_text}",
            )
        if value in seen:
            invalid(
                file,
                field,
                f"Value '{value}' appears more than once in field '{field}' in '{file}'.",
                f"Remove repeated values from '{field}'.",
            )
        seen.add(value)


def _check_search(model: object, file: str) -> None:
    _check_known_list(model.directions, "directions", _DIRECTIONS, file)
    _check_known_list(model.stop_types, "stop_types", _STOP_TYPES, file)
    _check_known_list(model.target_types, "target_types", _TARGET_TYPES, file)
    check_range(model.stop_percent, "stop_percent", file, positive=True)
    check_range(model.target_multiple, "target_multiple", file, positive=True)
    if model.seed_min_fr < model.good_region_min_fr:
        invalid(
            file,
            "seed_min_fr",
            f"Invalid value for field 'seed_min_fr' in '{file}': must be at least good_region_min_fr.",
            "Set 'seed_min_fr' to a value greater than or equal to 'good_region_min_fr'.",
        )


def _check_known_list(values, field, allowed, file) -> None:
    if not values:
        invalid(
            file,
            field,
            f"Field '{field}' must not be empty.",
            f"Allowed values: {', '.join(allowed)}.",
        )
    seen = set()
    for value in values:
        if value not in allowed:
            invalid(
                file,
                field,
                f"Unknown value '{value}' in field '{field}' in '{file}'.",
                f"Allowed values: {', '.join(allowed)}.",
            )
        if value in seen:
            invalid(
                file,
                field,
                f"Value '{value}' appears more than once in field '{field}' in '{file}'.",
                f"Keep each value once in '{field}'.",
            )
        seen.add(value)
