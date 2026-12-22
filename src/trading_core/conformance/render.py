import math

import numpy as np

from trading_core.contracts.trades import ExitReason, Trade

TIMESTAMP_FIELDS = ("entry_ts", "exit_ts")
LEVEL_FIELDS = ("stop_price", "target_price")
SIDE_NAMES = {1: "buy", -1: "sell"}


def render_comparison(result) -> str:
    if result.equal:
        return "equal"
    lines = [_headline(result)]
    for difference in result.differences:
        if difference.field == "trade" and result.kind in ("missing", "extra"):
            trade = (
                difference.expected if result.kind == "missing" else difference.actual
            )
            lines.append(f"  {result.kind} trade {result.index}: {render_trade(trade)}")
        else:
            expected = render_value(difference.field, difference.expected)
            actual = render_value(difference.field, difference.actual)
            lines.append(f"  {difference.field}: expected {expected}, actual {actual}")
    if result.context is not None:
        entries = (
            ("expected before", result.context.expected_before),
            ("expected after", result.context.expected_after),
            ("actual before", result.context.actual_before),
            ("actual after", result.context.actual_after),
        )
        for label, trade in entries:
            if trade is not None:
                lines.append(f"  {label}: {render_trade(trade)}")
    return "\n".join(lines)


def _headline(result) -> str:
    if result.kind == "trade":
        return f"not equal: trade {result.index} differs"
    if result.kind == "missing":
        return f"not equal: missing trade at index {result.index}"
    if result.kind == "extra":
        return f"not equal: extra trade at index {result.index}"
    if result.kind == "money_total":
        return "not equal: money totals differ"
    if result.kind == "overflow":
        return "not equal: overflow differs"
    if result.kind == "ambiguous_total":
        return "not equal: ambiguous total differs"
    if result.kind == "group_id":
        return f"not equal: duplicate group_id at trade {result.index}"
    return f"not equal: {result.kind}"


def render_trade(trade: Trade) -> str:
    side = render_value("side", trade.side)
    return (
        f"entry={render_value('entry_ts', trade.entry_ts)} "
        f"exit={render_value('exit_ts', trade.exit_ts)} "
        f"{side} {trade.contracts}@{trade.entry_price}->{trade.exit_price} "
        f"{render_value('exit_reason', trade.exit_reason)} "
        f"gross={render_value('gross', trade.gross)} "
        f"costs={render_value('costs', trade.costs)} "
        f"net={render_value('net', trade.net)} "
        f"ambiguous={render_value('ambiguous', trade.ambiguous)} "
        f"group={trade.group_id} mae={trade.mae} mfe={trade.mfe} "
        f"stop={render_level(trade.stop_price)} "
        f"target={render_level(trade.target_price)}"
    )


def render_value(field: str, value) -> str:
    if field in TIMESTAMP_FIELDS:
        return render_timestamp(value)
    if field == "exit_reason":
        return render_reason(value)
    if field in LEVEL_FIELDS:
        return render_level(value)
    if field == "side":
        return SIDE_NAMES.get(value, str(value))
    if field in ("ambiguous", "overflow"):
        return "yes" if value else "no"
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return str(value)
    return str(value)


def render_timestamp(value) -> str:
    try:
        return str(np.datetime64(value, "us").astype("datetime64[s]"))
    except (TypeError, ValueError):
        return str(value)


def render_reason(value) -> str:
    try:
        return ExitReason(int(value)).name.lower()
    except (TypeError, ValueError):
        return str(value)


def render_level(value) -> str:
    if value is None or value == 0:
        return "none"
    return str(value)
