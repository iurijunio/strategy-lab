import re
from typing import Any

from rich.text import Text

from strategy_lab.tui import formats, texts, theme

FAMILY_SORTS = ("timeframe", "lines", "best_fr", "median_fr")

_ENTRY_KEYS = (
    "family",
    "timeframe",
    "lines",
    "median_fr",
    "best_fr",
    "direction",
    "stop",
    "target",
    "window",
    "weekdays",
    "exit",
)


def strip_label(label: str) -> str:
    stripped = re.sub(r"\s*\([^()]*\)\s*$", "", label).strip()
    return stripped or label


def _range_body(bounds: dict[str, Any]) -> str:
    low, high = bounds["min"], bounds["max"]
    if low == high:
        return formats.decimal(low)
    return f"{formats.decimal(low)} - {formats.decimal(high)}"


def _stop_text(family: dict[str, Any]) -> str:
    pieces = []
    for kind, bounds in family["ranges_to_test"]["stop"].items():
        unit = texts.STOP_CELL_UNITS.get(kind, kind)
        pieces.append(f"{_range_body(bounds)} {unit}")
    return "; ".join(pieces) if pieces else texts.EMPTY


def _target_text(family: dict[str, Any]) -> str:
    return f"{_range_body(family['ranges_to_test']['target'])}x"


def _directions(codes: list[str]) -> Text:
    if not codes:
        return Text(texts.EMPTY)
    result = Text()
    for position, code in enumerate(codes):
        if position:
            result.append(", ")
        result.append(
            texts.DIRECTIONS.get(code, code),
            style=theme.DIRECTION_COLORS.get(code, ""),
        )
    return result


def _days(names: list[str]) -> str:
    return " ".join(texts.WEEKDAYS.get(day, day) for day in names)


def _window_cell(family: dict[str, Any]) -> Text:
    windows = family["windows"]
    if not windows:
        return Text(texts.EMPTY, style=theme.MUTED)
    if len(windows) == 1:
        window = windows[0]
        return Text(f"{window['start']} - {window['end']}", style=theme.MUTED)
    count = texts.WINDOW_COUNT.format(count=len(windows))
    return Text(count, style=theme.MUTED)


def _weekdays_cell(family: dict[str, Any]) -> Text:
    groups = family["weekday_groups"]
    if not groups:
        return Text(texts.EMPTY, style=theme.MUTED)
    if len(groups) == 1:
        return Text(_days(groups[0]), style=theme.MUTED)
    count = texts.WEEKDAY_GROUP_COUNT.format(count=len(groups))
    return Text(count, style=theme.MUTED)


def _exit_text(family: dict[str, Any]) -> str:
    return "; ".join(texts.EXIT_MODES.get(code, code) for code in family["exit_modes"])


def _exit_cell(family: dict[str, Any]) -> Text:
    return Text(_exit_text(family) or texts.EMPTY, style=theme.MUTED)


def _parameter_names(families: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for family in families:
        for name in family["ranges_to_test"]["parameters"]:
            if name not in names:
                names.append(name)
    return names


def family_columns(
    families: list[dict[str, Any]], labels: dict[str, str]
) -> list[tuple[str, str]]:
    columns = [(key, texts.FAMILY_COLUMNS[key]) for key in _ENTRY_KEYS]
    for name in _parameter_names(families):
        columns.append((f"parameters.{name}", strip_label(labels.get(name, name))))
    return columns


def grouping_line(items: list[dict[str, Any]]) -> Text:
    content = Text()
    for position, item in enumerate(items):
        if position:
            content.append("   ")
        content.append(f"{item['timeframe']}: ", style=theme.RUNNING)
        state = item["state"]
        if state == "ready":
            content.append(formats.number(item["count"]), style=theme.PROFIT)
        elif state == "failed":
            reason = texts.error_text(
                item["failure_code"] or "", item["failure_message"] or ""
            )
            word = texts.GROUPING_STATES["failed"]
            content.append(f"{word} ({reason})" if reason else word, style=theme.LOSS)
        else:
            word = texts.GROUPING_STATES.get(state, state)
            content.append(word, style=theme.GROUPING_COLORS.get(state, ""))
    return content


def family_row(
    family: dict[str, Any], columns: list[tuple[str, str]]
) -> tuple[Text, ...]:
    parameters = family["ranges_to_test"]["parameters"]
    cells = {
        "family": Text(family["id"]),
        "timeframe": Text(family["timeframe"], style=theme.RUNNING),
        "lines": formats.right(family["lines"]),
        "median_fr": formats.fr(family["median_fr"], bold=True),
        "best_fr": formats.fr(family["best_fr"]),
        "direction": _directions(family["directions"]),
        "stop": Text(_stop_text(family), style=theme.LOSS, justify="right"),
        "target": Text(_target_text(family), style=theme.PROFIT, justify="right"),
        "window": _window_cell(family),
        "weekdays": _weekdays_cell(family),
        "exit": _exit_cell(family),
    }
    row = []
    for key, _title in columns:
        if key.startswith("parameters."):
            bounds = parameters.get(key.removeprefix("parameters."))
            body = _range_body(bounds) if bounds is not None else texts.EMPTY
            row.append(Text(body, justify="right"))
        else:
            row.append(cells[key])
    return tuple(row)


def family_facts(family: dict[str, Any], labels: dict[str, str]) -> Text:
    entries: list[tuple[str, Text]] = []
    for name, bounds in family["ranges_to_test"]["parameters"].items():
        entries.append((strip_label(labels.get(name, name)), Text(_range_body(bounds))))
    entries.append(
        (texts.FAMILY_COLUMNS["stop"], Text(_stop_text(family), style=theme.LOSS))
    )
    entries.append(
        (texts.FAMILY_COLUMNS["target"], Text(_target_text(family), style=theme.PROFIT))
    )
    window_parts = [
        f"{window['start']} - {window['end']}" for window in family["windows"]
    ]
    entries.append(
        (
            texts.FAMILY_SUMMARY_TITLES["windows"],
            Text("; ".join(window_parts) or texts.EMPTY, style=theme.MUTED),
        )
    )
    group_parts = [_days(group) for group in family["weekday_groups"]]
    entries.append(
        (
            texts.FAMILY_SUMMARY_TITLES["weekday_groups"],
            Text("; ".join(group_parts) or texts.EMPTY, style=theme.MUTED),
        )
    )
    entries.append(
        (texts.FAMILY_COLUMNS["direction"], _directions(family["directions"]))
    )
    stop_types = "; ".join(
        texts.STOP_TYPES.get(code, code) for code in family["stop_types"]
    )
    entries.append((texts.FAMILY_SUMMARY_TITLES["stop_types"], Text(stop_types)))
    entries.append(
        (
            texts.FAMILY_SUMMARY_TITLES["exits"],
            Text(_exit_text(family) or texts.EMPTY, style=theme.MUTED),
        )
    )
    rounds = ", ".join(formats.number(number) for number in family["rounds"])
    entries.append((texts.FAMILY_SUMMARY_TITLES["rounds"], Text(rounds)))
    entries.append(
        (
            texts.FAMILY_COLUMNS["median_fr"],
            formats.fr(family["median_fr"], bold=True),
        )
    )
    entries.append((texts.FAMILY_COLUMNS["best_fr"], formats.fr(family["best_fr"])))
    width = max(len(title) for title, _value in entries)
    content = Text()
    for position, (title, value) in enumerate(entries):
        if position:
            content.append("\n")
        content.append(title.ljust(width), style=theme.MUTED)
        content.append("   ")
        content.append_text(value)
    return content
