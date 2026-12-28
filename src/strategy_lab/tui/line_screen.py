from typing import Any

from textual import work
from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import DataTable, Footer, Static

from strategy_lab.tui import texts
from strategy_lab.tui.line_fields import check_text, line_facts, trade_row
from strategy_lab.tui.problems import problem_text
from strategy_lab.tui.tables import fill_table

OPEN_SECONDS = 130.0


class LineScreen(ModalScreen[None]):
    AUTO_FOCUS = "#trades"
    BINDINGS = [("escape", "dismiss", texts.BACK)]

    def __init__(
        self, task_id: int, line: dict[str, Any], labels: dict[str, str]
    ) -> None:
        super().__init__()
        self._path = f"/searches/{task_id}/lines/{line['id']}"
        self._title = texts.OPENED_LINE.format(task=task_id, line=line["id"])
        self._line = line
        self._labels = labels

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="opened", classes="area", can_focus=False) as area:
            area.border_title = self._title
            yield Static(texts.NOT_VALIDATED, classes="not-validated")
            yield Static(line_facts(self._line, self._labels), id="line-facts")
            yield Static(id="line-check", markup=False)
            yield Static(texts.CALCULATING, id="line-note", markup=False)
            yield DataTable(id="trades", cursor_type="row")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#line-check").display = False
        self.query_one("#trades", DataTable).add_columns(*texts.TRADE_COLUMNS)
        self.open_line()

    @work
    async def open_line(self) -> None:
        note = self.query_one("#line-note", Static)
        try:
            answer = await self.app.api_session.client.get(
                self._path, timeout=OPEN_SECONDS
            )
        except Exception as exc:
            note.update(problem_text(exc))
            return
        trades = answer["trades"]
        self.query_one("#line-facts", Static).update(
            line_facts(answer["line"], self._labels)
        )
        check = self.query_one("#line-check", Static)
        check.update(check_text(answer["check"]))
        check.display = answer["check"]["result"] != "equal"
        note.update(texts.NO_TRADES)
        note.display = not trades
        fill_table(
            self.query_one("#trades", DataTable),
            {str(trade["number"]): trade_row(trade) for trade in trades},
        )
