from typing import Any

from textual import on, work
from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Checkbox, DataTable, Input, Select, Static

from strategy_lab.tui import formats, texts
from strategy_lab.tui.api.client import ApiRefusal
from strategy_lab.tui.line_fields import line_row, sort_columns
from strategy_lab.tui.line_filters import LineFilters
from strategy_lab.tui.line_screen import LineScreen
from strategy_lab.tui.problems import problem_text
from strategy_lab.tui.tables import current_key, fill_table

LINES_SECONDS = 120.0
PAGE_SIZE = 50


class Lines(VerticalScroll):
    can_focus = False
    BINDINGS = [
        ("n", "page(1)", texts.NEXT_PAGE),
        ("b", "page(-1)", texts.PREVIOUS_PAGE),
        ("f", "filters", texts.FILTERS),
        ("u", "reload", texts.RELOAD),
    ]

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self._search: dict[str, Any] | None = None
        self._labels: dict[str, str] = {}
        self._values: dict[str, Any] | None = None
        self._answer: dict[str, Any] | None = None
        self._shown: tuple[Any, ...] | None = None

    def compose(self) -> ComposeResult:
        yield Static(id="lines-search", markup=False)
        yield Static(texts.NOT_VALIDATED, classes="not-validated")
        yield LineFilters(id="filters")
        yield Static(id="lines-page", markup=False)
        yield Static(id="lines-note", markup=False)
        yield DataTable(id="line-rows", cursor_type="row")

    def open(self, task: dict[str, Any] | None) -> None:
        self.query_one("#line-rows").focus()
        old, self._search = self._search, task
        if task is None:
            self._clear(texts.NO_SELECTION, texts.CHOOSE_SEARCH)
        elif old is None or old["id"] != task["id"]:
            strategy = task["strategy"]
            label = self.app.strategy_labels.get(strategy, strategy)
            title = f"#{task['id']}  {label} · {task['instrument'].upper()}"
            self._clear(title, "")
            self._labels = self.app.parameter_labels.get(strategy, {})
            filters = self.query_one(LineFilters)
            filters.set_search(task["timeframes"] or (), self._labels)
            self._filters_changed()
        elif self._answer is None or (
            self._answer["rounds_finished"] != task["rounds_done"]
        ):
            self.action_reload()

    def _clear(self, title: str, note: str) -> None:
        self.workers.cancel_group(self, "lines")
        self._values = self._answer = self._shown = None
        self.query_one("#lines-search", Static).update(title)
        self.query_one("#lines-page", Static).update("")
        self.query_one("#line-rows", DataTable).clear()
        self._show_note(note)

    @on(Select.Changed)
    @on(Checkbox.Changed)
    @on(Input.Submitted)
    @on(Input.Blurred)
    def _filters_changed(self) -> None:
        if self._search is None:
            return
        filters = self.query_one(LineFilters)
        refused = filters.refused()
        if refused:
            self.workers.cancel_group(self, "lines")
            self._values = None
            filters.mark(refused)
            self._show_note(texts.FILTER_PROBLEM)
        elif filters.values() != self._values:
            self._values = filters.values()
            self.load_lines(1)

    @on(DataTable.HeaderSelected, "#line-rows")
    def _header_selected(self, event: DataTable.HeaderSelected) -> None:
        if event.column_key.value in sort_columns(self._labels):
            self.query_one(LineFilters).sort_by(event.column_key.value)

    @on(DataTable.RowSelected, "#line-rows")
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        lines = self._answer["lines"] if self._answer else []
        line = next((item for item in lines if item["id"] == event.row_key.value), None)
        if line is not None:
            self.app.push_screen(LineScreen(self._search["id"], line, self._labels))

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action != "page":
            return True
        if self._answer is None:
            return None
        page = self._answer["page"] + parameters[0]
        return 1 <= page <= self._answer["total_pages"] or None

    def action_page(self, step: int) -> None:
        if self._values is not None:
            self.load_lines(self._answer["page"] + step)

    def action_filters(self) -> None:
        self.query_one("#timeframe").focus()

    def action_reload(self) -> None:
        if self._values is not None:
            self.load_lines(self._answer["page"] if self._answer else 1)
        else:
            self._filters_changed()

    @work(exclusive=True, group="lines")
    async def load_lines(self, page: int) -> None:
        filters = self.query_one(LineFilters)
        filters.mark(None)
        self._show_note(texts.LOADING)
        request = (self._search["id"], self._values, page)
        try:
            answer = await self.app.api_session.client.get(
                f"/searches/{request[0]}/lines",
                params={**self._values, "page": page, "page_size": PAGE_SIZE},
                timeout=LINES_SECONDS,
            )
        except Exception as exc:
            field = exc.field if isinstance(exc, ApiRefusal) else None
            marked = filters.mark(field)
            self._show_note(texts.FILTER_PROBLEM if marked else problem_text(exc))
            return
        self._answer = answer
        self._show_lines(answer, request)

    def _show_lines(self, answer: dict[str, Any], request: tuple[Any, ...]) -> None:
        table = self.query_one("#line-rows", DataTable)
        if request != self._shown:
            self._shown = request
            left = table.scroll_x
            table.clear(columns=True)
            self._add_columns(table)
            table.call_after_refresh(table.scroll_to, x=left, y=0, animate=False)
        rows = {line["id"]: line_row(line, self._labels) for line in answer["lines"]}
        fill_table(table, rows, start=current_key(table))
        pages = f"{answer['page']}/{max(1, answer['total_pages'])}"
        done, total = answer["rounds_finished"], answer["rounds_total"]
        facts = (
            f"{texts.PAGE}: {pages}",
            f"{texts.AREAS['lines']}: {formats.number(answer['total_lines'])}",
            f"{texts.ROUNDS_DONE}: {formats.number(done)}/{formats.number(total)}",
        )
        self.query_one("#lines-page", Static).update("   ".join(facts))
        empty = texts.NO_FILTERED_LINES if done else texts.NO_LINES
        self._show_note("" if answer["lines"] else empty)
        self.refresh_bindings()

    def _add_columns(self, table: DataTable) -> None:
        arrow = "▲" if self._values["order"] == "asc" else "▼"
        for name, title in sort_columns(self._labels).items():
            sorted_by = name == self._values["sort"]
            table.add_column(f"{title} {arrow}" if sorted_by else title, key=name)
        table.add_column(texts.SWEEP)

    def _show_note(self, content: str) -> None:
        note = self.query_one("#lines-note", Static)
        note.update(content)
        note.display = bool(content)
