from collections.abc import Iterable
from datetime import datetime
from typing import Any

from rich.text import Text

from strategy_lab.tui import formats, texts, theme

METRICS = ("trades", "net", "drawdown", "best_fr")


def plain(value: float | None) -> str:
    if value is None:
        return texts.EMPTY
    return f"{value:,.10g}".translate(str.maketrans(",.", ".,"))


def _right(content: str) -> Text:
    return Text(content, justify="right")


def _days(names: Iterable[str]) -> str:
    return " ".join(texts.WEEKDAYS.get(name, name) for name in names)


def _stop(line: dict[str, Any]) -> str:
    kind = line["stop_type"]
    return f"{plain(line['stop'])} {texts.STOP_UNITS.get(kind, kind)}"


def _stop_cell(line: dict[str, Any]) -> str:
    kind = line["stop_type"]
    return f"{formats.decimal(line['stop'])} {texts.STOP_UNITS.get(kind, kind)}"


def _target(line: dict[str, Any]) -> str:
    return f"{plain(line['target'])}x"


def _target_cell(line: dict[str, Any]) -> str:
    return f"{formats.decimal(line['target'])}x"


def _yes_no(value: bool) -> str:
    return texts.YES.lower() if value else texts.NO.lower()


LINE_CELLS = {
    "timeframe": lambda line: Text(line["timeframe"], style=theme.RUNNING),
    "direction": lambda line: formats.direction(line["direction"]),
    "median_fr": lambda line: formats.fr(line["median_fr"], bold=True),
    "best_fr": lambda line: formats.fr(line["best_fr"]),
    "trades": lambda line: formats.right(line["trades"]),
    "net": lambda line: formats.signed(line["net"]),
    "drawdown": lambda line: formats.right(line["drawdown"], 2),
    "stop": lambda line: Text(_stop_cell(line), style=theme.LOSS, justify="right"),
    "target": lambda line: Text(
        _target_cell(line), style=theme.PROFIT, justify="right"
    ),
    "window.start": lambda line: Text(line["window"]["start"], style=theme.MUTED),
    "window.end": lambda line: Text(line["window"]["end"], style=theme.MUTED),
    "weekdays": lambda line: Text(_days(line["weekdays"]), style=theme.MUTED),
    "stop_type": lambda line: Text(_named(texts.STOP_TYPES, line["stop_type"])),
    "exit_mode": lambda line: Text(
        _named(texts.EXIT_MODES, line["exit_mode"]), style=theme.MUTED
    ),
    "round": lambda line: formats.right(line["round"]),
    "members": lambda line: formats.right(line["members"]),
}


def _named(names: dict[str, str], code: str) -> str:
    return names.get(code, code)


def sort_columns(labels: dict[str, str]) -> dict[str, str]:
    parameters = {f"parameters.{name}": label for name, label in labels.items()}
    return {**{key: texts.LINE_COLUMNS[key] for key in LINE_CELLS}, **parameters}


def line_row(line: dict[str, Any], labels: dict[str, str]) -> tuple[Text, ...]:
    return (
        *(cell(line) for cell in LINE_CELLS.values()),
        *(_right(plain(line["parameters"].get(name))) for name in labels),
        Text(_yes_no(line["to_scan"])),
    )


def line_facts(line: dict[str, Any], labels: dict[str, str]) -> Text:
    window = line["window"]
    sweep = _yes_no(line["to_scan"])
    if line["reason"]:
        sweep += f" ({_named(texts.LINE_REASONS, line['reason'])})"
    titles = texts.LINE_COLUMNS
    content = Text.assemble(
        (line["timeframe"], "bold"), "   ", formats.direction(line["direction"])
    )
    groups = (
        (
            (texts.ENTRIES, f"{window['start']} - {window['end']}"),
            (texts.FORCED_CLOSE, window["close"]),
            (titles["weekdays"], _days(line["weekdays"])),
        ),
        (
            (titles["stop"], _stop(line)),
            (titles["target"], f"{_target(line)} {texts.TIMES_THE_STOP}"),
            (titles["exit_mode"], _named(texts.EXIT_MODES, line["exit_mode"])),
        ),
        tuple(
            (labels.get(name, name), plain(value))
            for name, value in line["parameters"].items()
        ),
        (
            (titles["median_fr"], formats.number(line["median_fr"], 2)),
            (titles["best_fr"], formats.number(line["best_fr"], 2)),
            (titles["trades"], formats.number(line["trades"])),
            (titles["net"], formats.signed(line["net"])),
            (titles["drawdown"], formats.number(line["drawdown"], 2)),
        ),
        ((titles["members"], formats.number(line["members"])), (texts.SWEEP, sweep)),
    )
    for group in groups:
        content.append("\n")
        for position, (title, value) in enumerate(group):
            content.append(f"{'   ' if position else ''}{title}: ")
            content.append(value)
    return content


def check_text(check: dict[str, Any]) -> str:
    if check["result"] == "equal":
        return ""
    lines = [texts.LINE_DIFFERENT]
    if check["code_changed"]:
        lines.append(texts.LINE_CODE_CHANGED)
    for name in METRICS:
        stored, recomputed = check["stored"][name], check["recomputed"][name]
        lines.append(
            f"{texts.LINE_COLUMNS[name]}: {texts.STORED} {plain(stored)}, "
            f"{texts.RECOMPUTED} {plain(recomputed)}"
        )
    return "\n".join(lines)


def _moment(value: str) -> Text:
    return Text(datetime.fromisoformat(value).strftime("%d/%m/%Y %H:%M"))


def trade_row(trade: dict[str, Any]) -> tuple[Text, ...]:
    reason = _named(texts.EXIT_REASONS, trade["exit_reason"])
    return (
        formats.right(trade["number"]),
        formats.direction(trade["side"]),
        _moment(trade["entry_time"]),
        _moment(trade["exit_time"]),
        _right(plain(trade["entry_price"])),
        _right(plain(trade["exit_price"])),
        Text(reason),
        formats.signed(trade["net"]),
        _right(plain(trade["stop_price"])),
        _right(plain(trade["target_price"])),
        formats.right(trade["gross"], 2),
        formats.right(trade["costs"], 2),
        _right(plain(trade["mae"])),
        _right(plain(trade["mfe"])),
        Text(_yes_no(trade["ambiguous"]), style=theme.WARNING)
        if trade["ambiguous"]
        else Text(_yes_no(False)),
    )
