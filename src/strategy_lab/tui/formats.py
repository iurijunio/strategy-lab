from rich.text import Text

from strategy_lab.tui import texts, theme


def number(value: float | None, places: int = 0) -> str:
    if value is None:
        return texts.EMPTY
    return f"{value:,.{places}f}".translate(str.maketrans(",.", ".,"))


def decimal(value: float | None) -> str:
    if value is None:
        return texts.EMPTY
    return number(value, 2).rstrip("0").rstrip(",")


def duration(seconds: float | None) -> str:
    if seconds is None:
        return texts.EMPTY
    minutes, rest = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min {rest:02d} s" if minutes else f"{rest} s"


def signed(value: float | None) -> Text:
    if not value:
        return Text(number(value, 2), justify="right")
    color = theme.PROFIT if value > 0 else theme.LOSS
    sign = "+" if value > 0 else ""
    return Text(sign + number(value, 2), style=color, justify="right")


def right(value: float | None, places: int = 0) -> Text:
    return Text(number(value, places), justify="right")


def fr(value: float | None, places: int = 2, bold: bool = False) -> Text:
    styles = ["bold"] if bold else []
    if value:
        styles.append(theme.PROFIT if value > 0 else theme.LOSS)
    return Text(number(value, places), style=" ".join(styles), justify="right")


def direction(name: str) -> Text:
    return Text(
        texts.DIRECTIONS.get(name, name), style=theme.DIRECTION_COLORS.get(name, "")
    )


def task_state(task: dict) -> Text:
    pending = texts.PENDING.get(task["pending_request"])
    if pending and task["state"] == "running":
        return Text(pending, style=theme.WARNING)
    state = task["state"]
    if state == "queued" and not task["run_requested"]:
        return Text(texts.STORED_ONLY, style=theme.MUTED)
    color = theme.TASK_COLORS.get(state, theme.MUTED)
    return Text(texts.TASK_STATES.get(state, state), style=color)


def rounds(task: dict) -> str:
    return f"{number(task['rounds_done'])}/{number(task['total_rounds'])}"
