import copy
import re
from collections.abc import Iterable
from typing import Any

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import Checkbox, Input, Static

from strategy_lab.tui import texts

DEFAULT_SCOPE = "default"
NUMBER_PARTS = ("from", "to", "step")
INTEGER = re.compile(r"-?\d+")
DECIMAL = re.compile(r"-?\d+,\d+")


def shown_value(value: Any) -> str:
    return str(value).replace(".", ",")


def typed_value(text: str) -> int | float | str:
    text = text.strip()
    if INTEGER.fullmatch(text):
        return int(text)
    if DECIMAL.fullmatch(text):
        return float(text.replace(",", "."))
    if text.endswith("%"):
        return text.replace(",", ".").replace(" ", "")
    return text


class RangeRow(Horizontal):
    def __init__(
        self, parameter: str, label: str, scope: str, saved: dict[str, Any]
    ) -> None:
        super().__init__(classes="range-row")
        self.parameter = parameter
        self.scope = scope
        self._label = label
        self._saved = saved

    def compose(self) -> ComposeResult:
        scope = texts.OTHER_TIMEFRAMES if self.scope == DEFAULT_SCOPE else self.scope
        yield Static(self._label, classes="range-name", markup=False)
        yield Static(scope, classes="range-scope", markup=False)
        for part in NUMBER_PARTS:
            yield Input(shown_value(self._saved[part]), name=part, compact=True)
        yield Checkbox(value=self._saved["test_zero"], name="test_zero", compact=True)

    def part(self, name: str) -> Widget | None:
        return next((item for item in self.children if item.name == name), None)

    def changes(self) -> dict[str, Any]:
        changed = {}
        for part in self.query(Input):
            if part.value != shown_value(self._saved[part.name]):
                changed[part.name] = typed_value(part.value)
        test_zero = self.query_one(Checkbox).value
        if test_zero != self._saved["test_zero"]:
            changed["test_zero"] = test_zero
        return changed


class RangeTable(Vertical):
    def compose(self) -> ComposeResult:
        with Horizontal(id="range-titles", classes="range-row"):
            yield Static(texts.RANGE_COLUMNS[0], classes="range-name")
            yield Static(texts.RANGE_COLUMNS[1], classes="range-scope")
            for title in texts.RANGE_COLUMNS[2:-1]:
                yield Static(title, classes="range-title")
            yield Static(texts.RANGE_COLUMNS[-1], classes="range-title -last")

    async def load(
        self, ranges: dict[str, dict[str, Any]], labels: dict[str, str]
    ) -> None:
        await self.query(RangeRow).remove()
        await self.mount_all(
            RangeRow(parameter, label, scope, saved)
            for parameter, label in labels.items()
            for scope, saved in ranges.get(parameter, {}).items()
        )

    def show_timeframes(self, timeframes: Iterable[str]) -> None:
        rows = list(self.query(RangeRow))
        own = {(row.parameter, row.scope) for row in rows}
        for row in rows:
            if row.scope == DEFAULT_SCOPE:
                row.display = any(
                    (row.parameter, name) not in own for name in timeframes
                )
            else:
                row.display = row.scope in timeframes

    def changed_ranges(self, saved: dict[str, dict[str, Any]]) -> dict[str, Any]:
        ranges = copy.deepcopy(saved)
        for row in self.query(RangeRow):
            if row.display:
                ranges[row.parameter][row.scope].update(row.changes())
        return ranges

    def find(self, parameter: str, scope: str, part: str) -> Widget | None:
        for row in self.query(RangeRow):
            if (row.parameter, row.scope) == (parameter, scope):
                return row.part(part)
        return None
