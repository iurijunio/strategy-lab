import json
import shutil
from typing import Any


def terminal_width() -> int:
    return max(1, shutil.get_terminal_size((80, 24)).columns)


def clean_text(value: Any) -> str:
    return "".join(
        " " if ord(char) < 32 or 0x7F <= ord(char) <= 0x9F else char
        for char in str(value)
    )


def write_text(stream, text: str) -> None:
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        safe = text.encode(encoding, errors="replace").decode(
            encoding, errors="replace"
        )
    except (LookupError, TypeError):
        safe = text.encode("utf-8", errors="replace").decode("utf-8")
    stream.write(safe)


def fit(text: str, width: int) -> str:
    value = clean_text(text)
    if len(value) <= width:
        return value
    if width <= 3:
        return value[:width]
    return value[: width - 3] + "..."


def table(headers: list[str], rows: list[list[Any]], width: int) -> list[str]:
    if not headers:
        return []
    clean_headers = [clean_text(header) for header in headers]
    clean_rows = [[clean_text(cell) for cell in row] for row in rows]
    count = len(clean_headers)
    separator = "  "
    natural = []
    for index in range(count):
        values = [len(clean_headers[index])]
        values.extend(len(row[index]) for row in clean_rows)
        natural.append(max(values))
    available = max(1, width - len(separator) * (count - 1))
    widths = natural[:]
    while sum(widths) > available:
        index = max(range(count), key=lambda item: widths[item])
        if widths[index] <= 1:
            break
        widths[index] -= 1

    def format_row(values: list[str]) -> str:
        cells = [
            fit(values[index], widths[index]).ljust(widths[index])
            for index in range(count - 1)
        ]
        cells.append(fit(values[count - 1], widths[count - 1]))
        return fit(separator.join(cells).rstrip(), width)

    lines = [format_row(clean_headers)]
    lines.extend(format_row(row) for row in clean_rows)
    return lines


def vertical(
    records: list[dict[str, Any]], fields: list[tuple[str, str]], width: int
) -> list[str]:
    lines = []
    for index, record in enumerate(records):
        if index:
            lines.append("")
        for label, key in fields:
            value = display(record.get(key))
            lines.append(fit(f"{clean_text(label)}: {value}", width))
    return lines


def display(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict):
        return clean_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
    if isinstance(value, list):
        return clean_text(",".join(str(item) for item in value))
    return clean_text(str(value))


def number(value: Any, digits: int = 4) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def pick_columns(
    headers: list[str], width: int, tiers: list[tuple[int, list[str]]]
) -> list[int]:
    chosen = headers
    for threshold, labels in tiers:
        if width >= threshold:
            chosen = labels
            break
    return [headers.index(label) for label in chosen if label in headers]


def join_lines(lines: list[str], width: int) -> str:
    return "\n".join(fit(line, width) for line in lines) + "\n"
