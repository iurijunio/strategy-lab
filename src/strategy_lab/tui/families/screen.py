from typing import Any

from textual import on, work
from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import DataTable, Footer, Static

from strategy_lab.tui import formats, texts
from strategy_lab.tui.families.fields import family_facts
from strategy_lab.tui.line_fields import line_row, sort_columns
from strategy_lab.tui.line_screen import LineScreen
from strategy_lab.tui.problems import problem_text
from strategy_lab.tui.tables import current_key, fill_table

PAGE_SIZE = 50
FAMILY_SECONDS = 120.0


class FamilyScreen(ModalScreen[None]):
    AUTO_FOCUS = "#family-lines"
    BINDINGS = [
        ("escape", "dismiss", texts.BACK),
        ("n", "page(1)", texts.NEXT_PAGE),
        ("b", "page(-1)", texts.PREVIOUS_PAGE),
    ]

    def __init__(
        self, task_id: int, family: dict[str, Any], labels: dict[str, str]
    ) -> None:
        super().__init__()
        self._task_id = task_id
        self._family = family
        self._labels = labels
        self._sort = "median_fr"
        self._order = "desc"
        self._answer: dict[str, Any] | None = None
        self._shown: tuple[Any, ...] | None = None
        self._wanted: tuple[Any, ...] | None = None
        self._title = texts.OPENED_FAMILY.format(task=task_id, family=family["id"])

    def compose(self) -> ComposeResult:
        with VerticalScroll(
            id="family-opened", classes="area", can_focus=False
        ) as opened:
            opened.border_title = self._title
            yield Static(family_facts(self._family, self._labels), id="family-facts")
            yield Static(id="family-page", markup=False)
            yield Static(texts.LOADING, id="family-note", markup=False)
            yield DataTable(id="family-lines", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#family-lines", DataTable).focus()
        self.load_lines(1)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action != "page":
            return True
        if self._answer is None:
            return None
        page = self._answer["page"] + parameters[0]
        return 1 <= page <= self._answer["total_pages"] or None

    def action_page(self, step: int) -> None:
        if self._answer is not None:
            self.load_lines(self._answer["page"] + step)

    @on(DataTable.HeaderSelected, "#family-lines")
    def _header_selected(self, event: DataTable.HeaderSelected) -> None:
        name = event.column_key.value
        if name in sort_columns(self._labels):
            self._sort_by(name)

    def _sort_by(self, name: str) -> None:
        if name == self._sort:
            self._order = "asc" if self._order == "desc" else "desc"
        else:
            self._sort = name
        self.load_lines(1)

    @on(DataTable.RowSelected, "#family-lines")
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        lines = self._answer["lines"] if self._answer else []
        line = next((item for item in lines if item["id"] == event.row_key.value), None)
        if line is not None:
            self.app.push_screen(LineScreen(self._task_id, line, self._labels))

    @work(exclusive=True, group="family-lines")
    async def load_lines(self, page: int) -> None:
        self._show_note(texts.LOADING)
        request = (self._task_id, self._sort, self._order, page)
        self._wanted = request
        path = f"/searches/{self._task_id}/families/{self._family['id']}/lines"
        try:
            answer = await self.app.api_session.client.get(
                path,
                params={
                    "sort": self._sort,
                    "order": self._order,
                    "page": page,
                    "page_size": PAGE_SIZE,
                },
                timeout=FAMILY_SECONDS,
            )
        except Exception as exc:
            if self._wanted == request:
                self._show_note(problem_text(exc))
            return
        if self._wanted != request:
            return
        self._answer = answer
        self._show_lines(answer, request)

    def _show_lines(self, answer: dict[str, Any], request: tuple[Any, ...]) -> None:
        table = self.query_one("#family-lines", DataTable)
        if request != self._shown:
            self._shown = request
            left = table.scroll_x
            table.clear(columns=True)
            self._add_columns(table)
            table.call_after_refresh(table.scroll_to, x=left, y=0, animate=False)
        rows = {line["id"]: line_row(line, self._labels) for line in answer["lines"]}
        fill_table(table, rows, start=current_key(table))
        pages = f"{answer['page']}/{max(1, answer['total_pages'])}"
        facts = (
            f"{texts.PAGE}: {pages}",
            f"{texts.AREAS['lines']}: {formats.number(answer['total_lines'])}",
        )
        self.query_one("#family-page", Static).update("   ".join(facts))
        self._show_note("" if answer["lines"] else texts.NO_LINES)
        self.refresh_bindings()

    def _add_columns(self, table: DataTable) -> None:
        arrow = "▲" if self._order == "asc" else "▼"
        for name, title in sort_columns(self._labels).items():
            sorted_by = name == self._sort
            table.add_column(f"{title} {arrow}" if sorted_by else title, key=name)
        table.add_column(texts.SWEEP)

    def _show_note(self, content: str) -> None:
        note = self.query_one("#family-note", Static)
        note.update(content)
        note.display = bool(content)
