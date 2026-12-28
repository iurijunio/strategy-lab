import re

_LINE_ID = re.compile(r"([1-9][0-9]*)-(0|[1-9][0-9]*)")


def format_line_id(round_number: int, line_index: int) -> str:
    if type(round_number) is not int or round_number < 1:
        raise ValueError("round_number must be a positive integer")
    if type(line_index) is not int or line_index < 0:
        raise ValueError("line_index must be a non-negative integer")
    return f"{round_number}-{line_index}"


def parse_line_id(text: str) -> tuple[int, int] | None:
    if not isinstance(text, str):
        return None
    match = _LINE_ID.fullmatch(text)
    if match is None:
        return None
    try:
        return int(match.group(1)), int(match.group(2))
    except ValueError:
        return None
