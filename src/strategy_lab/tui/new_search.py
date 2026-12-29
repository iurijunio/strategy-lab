import asyncio
from typing import Any

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, Checkbox, Input, Select, SelectionList, Static

from strategy_lab.tui import formats, texts
from strategy_lab.tui.api.client import ApiRefusal
from strategy_lab.tui.problems import problem_text
from strategy_lab.tui.range_rows import RangeTable

PLAN_DELAY = 0.4
PLAN_SECONDS = 120.0


class SearchCreated(Message):
    def __init__(self, task_id: int) -> None:
        super().__init__()
        self.task_id = task_id


class NewSearch(VerticalScroll):
    can_focus = False

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self._strategies: dict[str, dict[str, Any]] = {}
        self._asking = False
        self._timeframes: list[str] = []
        self._directions: list[str] = []
        self._ranges: dict[str, dict[str, Any]] = {}
        self._planned: dict[str, Any] | None = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="choices"):
            for name in ("strategy", "instrument"):
                select = Select[str]([], id=name, prompt=texts.CHOOSE)
                select.border_title = texts.SEARCH_FIELDS[name]
                yield select
        with Vertical(id="form"):
            with Horizontal(id="marks"):
                for name in ("timeframes", "directions"):
                    marks = SelectionList[str](id=name)
                    marks.border_title = texts.SEARCH_FIELDS[name]
                    yield marks
            with RangeTable(id="ranges", classes="frame") as ranges:
                ranges.border_title = texts.RANGES
        yield Static(id="plan", markup=False)
        yield Static(id="search-problem", markup=False)
        with Horizontal(id="create"):
            yield Button(texts.START_SEARCH, id="start", variant="primary")
            yield Button(texts.STORE_SEARCH, id="store")

    def on_mount(self) -> None:
        self._block("")

    def open(self) -> None:
        self.query_one("#strategy").focus()
        form = self.query_one("#form")
        if self._asking or form.disabled:
            return
        if not self._strategies:
            self._asking = True
            self.load_choices()
        elif self._blank() or not form.display:
            self._choice_changed()
        elif self._planned is None:
            self._form_changed()

    def _blank(self) -> bool:
        return any(select.is_blank() for select in self.query(Select))

    def _ready(self) -> bool:
        strategy, instrument = self._strategies.get(self._strategy), self._instrument
        if self._blank() or strategy is None:
            return False
        return instrument in strategy["instruments"] and instrument in self._ranges

    @property
    def _strategy(self) -> str:
        return self.query_one("#strategy", Select).value

    @property
    def _instrument(self) -> str:
        return self.query_one("#instrument", Select).value

    @work(group="choices")
    async def load_choices(self) -> None:
        client = self.app.api_session.client
        try:
            strategies = (await client.get("/strategies"))["strategies"]
            instruments = (await client.get("/instruments"))["instruments"]
        except Exception as exc:
            self._block(problem_text(exc))
            return
        finally:
            self._asking = False
        self._strategies = {item["name"]: item for item in strategies}
        names = [item["instrument"] for item in instruments]
        if not strategies or not names:
            self._block(texts.NO_CHOICES)
            return
        ready = strategies[0]["instruments"]
        self._set_options("strategy", [(s["label"], s["name"]) for s in strategies])
        self._set_options(
            "instrument",
            [(name.upper(), name) for name in names],
            next((name for name in names if name in ready), names[0]),
        )

    def _set_options(
        self, name: str, options: list[tuple[str, str]], value: str | None = None
    ) -> None:
        select = self.query_one(f"#{name}", Select)
        select.set_options(options)
        select.value = value or options[0][1]

    @on(Select.Changed)
    def _choice_changed(self) -> None:
        if self._blank():
            self.workers.cancel_group(self, "plan")
            self.workers.cancel_group(self, "form")
            self.query_one("#form").display = False
            self._block("")
            return
        self.load_form(self._strategy, self._instrument)

    @work(exclusive=True, group="form")
    async def load_form(self, strategy: str, instrument: str) -> None:
        self.workers.cancel_group(self, "plan")
        self.query_one("#form").display = False
        if instrument not in self._strategies[strategy]["instruments"]:
            self._block(texts.NO_RANGES)
            return
        self._block(texts.LOADING)
        try:
            sheet = await self._fields(f"instruments/{instrument}")
            search = await self._fields("search")
            ranges = (await self._fields(f"strategies/{strategy}"))["instruments"]
        except Exception as exc:
            self._block(problem_text(exc))
            return
        self._ranges = ranges["value"]
        self._timeframes = sheet["timeframes"]["value"] or []
        self._directions = search["directions"]["value"]
        own = self._ranges[instrument]
        scopes = {scope for item in own.values() for scope in item} - {"default"}
        self._set_marks("timeframes", {*self._timeframes, *scopes}, self._timeframes)
        self._set_marks("directions", texts.DIRECTIONS, self._directions)
        labels = self._strategies[strategy]["parameter_labels"]
        await self.query_one(RangeTable).load(own, labels)
        self.query_one("#form").display = True
        self._form_changed()

    async def _fields(self, name: str) -> dict[str, Any]:
        client = self.app.api_session.client
        return (await client.get("/config", params={"name": name}))["fields"]

    def _set_marks(self, name: str, options: Any, marked: list[str]) -> None:
        if name == "timeframes":
            options = sorted(options, key=lambda item: (len(item), item))
        marks = self.query_one(f"#{name}", SelectionList)
        marks.clear_options()
        marks.add_options(
            (texts.DIRECTIONS.get(item, item), item, item in marked) for item in options
        )

    @on(SelectionList.SelectedChanged)
    @on(Input.Changed)
    @on(Checkbox.Changed)
    def _form_changed(self) -> None:
        if not self.query_one("#form").display:
            return
        if not self._ready():
            self._block("")
            return
        self.query_one(RangeTable).show_timeframes(self._marked("timeframes"))
        self._block(texts.PLANNING)
        self.make_plan()

    def _marked(self, name: str) -> list[str]:
        marks = self.query_one(f"#{name}", SelectionList)
        selected = set(marks.selected)
        return [item.value for item in marks.options if item.value in selected]

    def _body(self) -> dict[str, Any]:
        changes: dict[str, Any] = {}
        timeframes, directions = self._marked("timeframes"), self._marked("directions")
        if set(timeframes) != set(self._timeframes):
            changes[f"instruments/{self._instrument}"] = {"timeframes": timeframes}
        if set(directions) != set(self._directions):
            changes["search"] = {"directions": directions}
        saved = self._ranges[self._instrument]
        ranges = self.query_one(RangeTable).changed_ranges(saved)
        if ranges != saved:
            changes[f"strategies/{self._strategy}"] = {
                "instruments": {**self._ranges, self._instrument: ranges}
            }
        return {
            "strategy": self._strategy,
            "instrument": self._instrument,
            "changes": changes,
        }

    @work(exclusive=True, group="plan")
    async def make_plan(self) -> None:
        await asyncio.sleep(PLAN_DELAY)
        if not self._ready() or not self.query_one("#form").display:
            return
        body = self._body()
        try:
            plan = await self.app.api_session.client.post(
                "/searches/plan", body=body, timeout=PLAN_SECONDS
            )
        except Exception as exc:
            self._refused(exc)
            return
        self._block("")
        self.query_one("#plan", Static).update(_plan_text(plan))
        self._planned = body
        self._allow(True)

    @on(Button.Pressed, "#start, #store")
    def _create_pressed(self, event: Button.Pressed) -> None:
        planned = self._planned
        current = (self._strategy, self._instrument)
        if planned is None or not self._ready():
            return
        if (planned["strategy"], planned["instrument"]) != current:
            return
        body = {**planned, "run": event.button.id == "start"}
        self._block(texts.CREATING)
        self._lock(True)
        self.create_search(body)

    @work(group="create")
    async def create_search(self, body: dict[str, Any]) -> None:
        try:
            answer = await self.app.api_session.client.post(
                "/searches", body=body, timeout=PLAN_SECONDS
            )
        except Exception as exc:
            self._refused(exc)
            return
        finally:
            self._lock(False)
        self.post_message(SearchCreated(answer["id"]))
        self._form_changed()

    def _lock(self, locked: bool) -> None:
        for name in ("choices", "form"):
            self.query_one(f"#{name}").disabled = locked

    def _refused(self, error: Exception) -> None:
        field = error.field if isinstance(error, ApiRefusal) else None
        widget = self._field_widget(field or "")
        if widget is None:
            place = f" ({field})" if field else ""
            self._block(problem_text(error) + place)
            return
        name = "range" if field.startswith("instruments.") else field
        self._block(texts.FIELD_PROBLEMS[name])
        widget.add_class("-refused")

    def _field_widget(self, field: str) -> Widget | None:
        if field in ("timeframes", "directions"):
            return self.query_one(f"#{field}")
        path = field.split(".")
        if len(path) != 5 or path[:2] != ["instruments", self._instrument]:
            return None
        return self.query_one(RangeTable).find(*path[2:])

    def _block(self, problem: str) -> None:
        self._planned = None
        self._allow(False)
        self.query(".-refused").remove_class("-refused")
        self.query_one("#plan", Static).update("")
        self.query_one("#search-problem", Static).update(problem)

    def _allow(self, allowed: bool) -> None:
        for button in self.query("#create Button"):
            button.disabled = not allowed


def _plan_text(plan: dict[str, Any]) -> str:
    rounds = formats.number(plan["total_rounds"])
    combinations = formats.number(plan["total_combinations"])
    lines = [
        f"{texts.PLAN_ROUNDS}: {rounds}   {texts.PLAN_COMBINATIONS}: {combinations}"
    ]
    warnings = [
        texts.PLAN_WARNINGS.get(item["code"], item["message"])
        for item in plan["warnings"]
    ]
    lines += [f"{texts.WARNING}: {text}" for text in dict.fromkeys(warnings)]
    return "\n".join(lines)
