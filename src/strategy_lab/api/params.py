import re

from strategy_lab.errors import SlabError

_INT64_MAX = 2**63 - 1
_INT64_MIN = -(2**63)
_TASK_ID = re.compile(r"[1-9][0-9]{0,18}")
_INTEGER = re.compile(r"[+-]?[0-9]{1,19}")


def usage_error(name: str, message: str) -> SlabError:
    return SlabError(
        "usage_error",
        message,
        "Check the request parameters and body.",
        field=name,
    )


def valid_text(value: str, name: str) -> str:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise usage_error(name, f"Text in '{name}' must be valid UTF-8.") from None
    return value


def parse_task_id(text: str) -> int:
    if not isinstance(text, str) or _TASK_ID.fullmatch(text) is None:
        raise usage_error(
            "task_id",
            "Path parameter 'task_id' must be a positive integer.",
        )
    value = int(text)
    if value > _INT64_MAX:
        raise usage_error(
            "task_id",
            "Path parameter 'task_id' is out of range.",
        )
    return value


def parse_query_int(text: str, name: str) -> int:
    if not isinstance(text, str) or _INTEGER.fullmatch(text) is None:
        raise usage_error(name, f"Parameter '{name}' must be an integer.")
    value = int(text)
    if value < _INT64_MIN or value > _INT64_MAX:
        raise usage_error(name, f"Parameter '{name}' is out of range.")
    return value
