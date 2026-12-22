import re

_NAME = re.compile(r"[a-z0-9_]+")


def is_valid_name(value: str) -> bool:
    return isinstance(value, str) and _NAME.fullmatch(value) is not None
