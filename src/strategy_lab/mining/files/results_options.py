from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import math
import re
import sys
from typing import Any

from strategy_lab.errors import SlabError

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DIRECTIONS = ("long", "short", "both")
ORDERS = ("asc", "desc")
PARAMETER_PREFIX = "parameters."
QUERY_PARAMETERS = frozenset(
    {
        "round",
        "timeframe",
        "direction",
        "weekdays",
        "start_from",
        "end_until",
        "min_fr",
        "min_trades",
        "min_net",
        "sweep",
        "sort",
        "order",
        "page",
        "page_size",
    }
)
FIXED_SORTS = frozenset(
    {
        "round",
        "timeframe",
        "direction",
        "stop_type",
        "exit_mode",
        "stop",
        "target",
        "window.start",
        "window.end",
        "weekdays",
        "trades",
        "net",
        "drawdown",
        "best_fr",
        "median_fr",
        "members",
    }
)
_INTEGER = re.compile(r"[+-]?[0-9]+")
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_TIME = re.compile(r"(?:([01][0-9]|2[0-3]):([0-5][0-9])|(24):(00))")
_TIMEFRAME = re.compile(r"M([1-9][0-9]{0,3})")
_PARAMETER_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1
_DIGIT_LIMIT = sys.get_int_max_str_digits()


@dataclass(frozen=True, slots=True)
class LineQuery:
    round_number: int | None = None
    timeframes: tuple[str, ...] = ()
    direction: str | None = None
    weekday_mask: int | None = None
    start_from: int | None = None
    end_until: int | None = None
    min_fr: float | None = None
    min_trades: int | None = None
    min_net: float | None = None
    sweep: bool = False
    sort: str = "median_fr"
    order: str = "desc"
    page: int = 1
    page_size: int = 20


def usage_error(name: str, message: str) -> SlabError:
    return SlabError(
        "usage_error",
        message,
        "Check the query parameters of the request.",
        field=name,
    )


def _parse_int(text: str, name: str) -> int:
    if _INTEGER.fullmatch(text) is None:
        raise usage_error(name, f"Parameter '{name}' must be an integer.")
    digits = text[1:] if text[:1] in "+-" else text
    if _DIGIT_LIMIT and len(digits) > _DIGIT_LIMIT:
        raise usage_error(name, f"Parameter '{name}' is out of range.")
    significant = digits.lstrip("0")
    if len(significant) > 19:
        raise usage_error(name, f"Parameter '{name}' is out of range.")
    if not significant:
        return 0
    value = int(significant)
    if text.startswith("-"):
        value = -value
    if value < _INT64_MIN or value > _INT64_MAX:
        raise usage_error(name, f"Parameter '{name}' is out of range.")
    return value


def _parse_number(text: str, name: str) -> float:
    if _NUMBER.fullmatch(text) is None:
        raise usage_error(name, f"Parameter '{name}' must be a number.")
    value = float(text)
    if not math.isfinite(value):
        raise usage_error(name, f"Parameter '{name}' must be a finite number.")
    return value


def _parse_minute(text: str, name: str) -> int:
    match = _TIME.fullmatch(text)
    if match is None:
        raise usage_error(name, f"Parameter '{name}' must be a time as HH:MM.")
    if match.group(1) is not None:
        return int(match.group(1)) * 60 + int(match.group(2))
    return 1440


def _split_values(text: str, name: str) -> list[str]:
    tokens = text.split(",")
    if any(token == "" for token in tokens):
        raise usage_error(name, f"Parameter '{name}' contains an empty value.")
    seen = set()
    for token in tokens:
        if token in seen:
            raise usage_error(name, f"Repeated value '{token}' in parameter '{name}'.")
        seen.add(token)
    return tokens


def parse_line_query(
    params: Iterable[tuple[str, str]] = (),
    *,
    max_page_size: int | None = 200,
    extra_sorts: Iterable[str] = (),
) -> LineQuery:
    if isinstance(params, Mapping):
        raise TypeError(
            "query parameters must be an iterable of (name, value) pairs, not a mapping"
        )
    values: dict[str, str] = {}
    for item in params:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise TypeError("each query parameter must be a (name, value) pair")
        name, value = item
        if not isinstance(name, str) or name not in QUERY_PARAMETERS:
            label = name if isinstance(name, str) else str(name)
            raise usage_error(label, f"Unknown query parameter '{label}'.")
        if name in values:
            raise usage_error(name, f"Query parameter '{name}' must appear once.")
        if not isinstance(value, str):
            raise usage_error(name, f"Query parameter '{name}' must be text.")
        values[name] = value
    round_number = None
    if "round" in values:
        round_number = _parse_int(values["round"], "round")
        if round_number < 1:
            raise usage_error("round", "Parameter 'round' must be one or more.")
    timeframes: tuple[str, ...] = ()
    if "timeframe" in values:
        tokens = _split_values(values["timeframe"], "timeframe")
        for token in tokens:
            match = _TIMEFRAME.fullmatch(token)
            if match is None or not 1 <= int(match.group(1)) <= 1440:
                raise usage_error(
                    "timeframe",
                    f"Unknown timeframe '{token}' in parameter 'timeframe'.",
                )
        timeframes = tuple(tokens)
    direction = values.get("direction")
    if direction is not None and direction not in DIRECTIONS:
        raise usage_error(
            "direction", f"Unknown direction '{direction}' in parameter 'direction'."
        )
    weekday_mask = None
    if "weekdays" in values:
        tokens = _split_values(values["weekdays"], "weekdays")
        mask = 0
        for token in tokens:
            if token not in WEEKDAYS:
                raise usage_error(
                    "weekdays", f"Unknown weekday '{token}' in parameter 'weekdays'."
                )
            mask |= 1 << WEEKDAYS.index(token)
        weekday_mask = mask
    start_from = (
        _parse_minute(values["start_from"], "start_from")
        if "start_from" in values
        else None
    )
    end_until = (
        _parse_minute(values["end_until"], "end_until")
        if "end_until" in values
        else None
    )
    min_fr = _parse_number(values["min_fr"], "min_fr") if "min_fr" in values else None
    min_trades = (
        _parse_int(values["min_trades"], "min_trades")
        if "min_trades" in values
        else None
    )
    min_net = (
        _parse_number(values["min_net"], "min_net") if "min_net" in values else None
    )
    sweep = False
    if "sweep" in values:
        if values["sweep"] == "true":
            sweep = True
        elif values["sweep"] != "false":
            raise usage_error("sweep", "Parameter 'sweep' must be true or false.")
    sort = values.get("sort", "median_fr")
    if sort.startswith(PARAMETER_PREFIX):
        parameter = sort[len(PARAMETER_PREFIX) :]
        if _PARAMETER_NAME.fullmatch(parameter) is None:
            raise usage_error(
                "sort", f"Unknown sort column '{sort}' in parameter 'sort'."
            )
    elif sort not in FIXED_SORTS and sort not in set(extra_sorts):
        raise usage_error("sort", f"Unknown sort column '{sort}' in parameter 'sort'.")
    order = values.get("order", "desc")
    if order not in ORDERS:
        raise usage_error(
            "order", f"Parameter 'order' must be asc or desc, got '{order}'."
        )
    page = 1
    if "page" in values:
        page = _parse_int(values["page"], "page")
        if page < 1:
            raise usage_error("page", "Parameter 'page' must be one or more.")
    page_size = 20
    if "page_size" in values:
        page_size = _parse_int(values["page_size"], "page_size")
        if page_size < 1:
            raise usage_error("page_size", "Parameter 'page_size' must be one or more.")
        if max_page_size is not None and page_size > max_page_size:
            raise usage_error(
                "page_size",
                f"Parameter 'page_size' must be at most {max_page_size}.",
            )
    return LineQuery(
        round_number=round_number,
        timeframes=timeframes,
        direction=direction,
        weekday_mask=weekday_mask,
        start_from=start_from,
        end_until=end_until,
        min_fr=min_fr,
        min_trades=min_trades,
        min_net=min_net,
        sweep=sweep,
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
    )


def validate_parameter_sort(options: LineQuery, parameter_names: Any) -> LineQuery:
    if options.sort.startswith(PARAMETER_PREFIX):
        parameter = options.sort[len(PARAMETER_PREFIX) :]
        if parameter not in set(parameter_names):
            raise usage_error(
                "sort",
                f"Unknown parameter '{parameter}' in sort column '{options.sort}'.",
            )
    return options
