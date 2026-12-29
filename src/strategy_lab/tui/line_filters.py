from collections.abc import Iterable
from typing import Any

from textual.app import ComposeResult
from textual.containers import Container, Horizontal
from textual.widget import Widget
from textual.widgets import Checkbox, Input, Select, Static

from strategy_lab.tui import texts
from strategy_lab.tui.line_fields import sort_columns
from strategy_lab.tui.range_rows import typed_value

CHOICES = ("timeframe", "direction")
TIMES = ("start_from", "end_until")
NUMBERS = ("min_fr", "min_trades", "min_net")
DEFAULT_SORT = "median_fr"


class LineFilters(Container):
    def compose(self) -> ComposeResult:
        yield from _field("timeframe", _choice("timeframe", ()))
        yield from _field("direction", _choice("direction", _directions()))
        for name in (*TIMES, *NUMBERS):
            placeholder = texts.TIME_EXAMPLE if name in TIMES else ""
            yield from _field(
                name, Input(id=name, placeholder=placeholder, compact=True)
            )
        yield from _field("sweep", Checkbox(id="sweep", compact=True))
        sort = Select[str](
            _options(sort_columns({})),
            id="sort",
            allow_blank=False,
            value=DEFAULT_SORT,
            compact=True,
        )
        yield from _field("sort", sort)
        yield from _field("ascending", Checkbox(id="ascending", compact=True))
        with Horizontal(id="days"):
            yield Static(texts.LINE_FILTERS["weekdays"], classes="filter-name")
            for name, title in texts.WEEKDAYS.items():
                yield Checkbox(title, id=name, compact=True)

    def set_search(self, timeframes: Iterable[str], labels: dict[str, str]) -> None:
        self.query_one("#timeframe", Select).set_options((t, t) for t in timeframes)
        sort = self.query_one("#sort", Select)
        columns, old = sort_columns(labels), sort.value
        sort.set_options(_options(columns))
        sort.value = old if old in columns else DEFAULT_SORT

    def sort_by(self, column: str) -> None:
        sort = self.query_one("#sort", Select)
        if sort.value == column:
            self.query_one("#ascending", Checkbox).toggle()
        else:
            sort.value = column

    def refused(self) -> str | None:
        for name in NUMBERS:
            text = self.query_one(f"#{name}", Input).value.strip()
            if text and isinstance(typed_value(text), str):
                return name
        return None

    def values(self) -> dict[str, Any]:
        values = {
            "sort": self.query_one("#sort", Select).value,
            "order": "asc" if self._checked("ascending") else "desc",
        }
        for name in CHOICES:
            choice = self.query_one(f"#{name}", Select)
            if not choice.is_blank():
                values[name] = choice.value
        for name in (*TIMES, *NUMBERS):
            text = self.query_one(f"#{name}", Input).value.strip()
            if text:
                values[name] = text if name in TIMES else typed_value(text)
        days = [name for name in texts.WEEKDAYS if self._checked(name)]
        if days:
            values["weekdays"] = ",".join(days)
        if self._checked("sweep"):
            values["sweep"] = "true"
        return values

    def mark(self, name: str | None) -> bool:
        self.query(".-refused").remove_class("-refused")
        if name not in (*TIMES, *NUMBERS):
            return False
        self.query_one(f"#{name}").add_class("-refused")
        return True

    def _checked(self, name: str) -> bool:
        return self.query_one(f"#{name}", Checkbox).value


def _field(name: str, widget: Widget) -> ComposeResult:
    with Horizontal(classes="filter"):
        yield Static(texts.LINE_FILTERS[name], classes="filter-name")
        yield widget


def _choice(name: str, options: Iterable[tuple[str, str]]) -> Select[str]:
    return Select[str](options, id=name, prompt=texts.ANY, compact=True)


def _directions() -> list[tuple[str, str]]:
    return _options(texts.DIRECTIONS)


def _options(names: dict[str, str]) -> list[tuple[str, str]]:
    return [(title, name) for name, title in names.items()]
