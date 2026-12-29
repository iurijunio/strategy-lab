import asyncio
from typing import Any

from textual import on, work
from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import ContentSwitcher, DataTable, Static

from strategy_lab.tui import formats, texts
from strategy_lab.tui.api.client import ApiRefusal
from strategy_lab.tui.families.fields import (
    FAMILY_SORTS,
    family_columns,
    family_row,
    grouping_line,
)
from strategy_lab.tui.families.screen import FamilyScreen
from strategy_lab.tui.problems import problem_text
from strategy_lab.tui.tables import current_key, fill_table

PAGE_SIZE = 50
FAMILY_SECONDS = 120.0
FOLLOW_SECONDS = 3.0
PENDING_STATES = ("waiting", "queued", "running")
ACTIVE_STATES = ("queued", "running")
STOP_STATES = ("cancelled", "failed", "paused")


class FamiliesArea(VerticalScroll):
    can_focus = False
    BINDINGS = [
        ("o", "sort_next", texts.NEXT_SORT),
        ("d", "invert_order", texts.INVERT_ORDER),
        ("n", "page(1)", texts.NEXT_PAGE),
        ("b", "page(-1)", texts.PREVIOUS_PAGE),
        ("u", "reload", texts.RELOAD),
    ]

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self._search: dict[str, Any] | None = None
        self._labels: dict[str, str] = {}
        self._sort = "median_fr"
        self._order = "desc"
        self._answer: dict[str, Any] | None = None
        self._shown: tuple[Any, ...] | None = None
        self._wanted: tuple[Any, ...] | None = None
        self._grouping: list[dict[str, Any]] = []
        self._ready: tuple[str, ...] | None = None
        self._retried = False

    def compose(self) -> ComposeResult:
        yield Static(id="families-search", markup=False)
        yield Static(id="families-groups", markup=False)
        yield Static(id="families-page", markup=False)
        yield Static(id="families-note", markup=False)
        yield DataTable(id="family-rows", cursor_type="row", zebra_stripes=True)

    def open(self, task: dict[str, Any] | None) -> None:
        self.query_one("#family-rows", DataTable).focus()
        old, self._search = self._search, task
        if task is None:
            self._clear(texts.NO_SELECTION, texts.CHOOSE_SEARCH)
            return
        if old is None or old["id"] != task["id"]:
            strategy = task["strategy"]
            label = self.app.strategy_labels.get(strategy, strategy)
            title = f"#{task['id']}  {label} · {task['instrument'].upper()}"
            self._labels = self.app.parameter_labels.get(strategy, {})
            self._sort = "median_fr"
            self._order = "desc"
            self._clear(title, "")
            self.load_families(1)
        elif self._answer is None or (
            self._answer["rounds_finished"] != task["rounds_done"]
        ):
            self.load_families(self._answer["page"] if self._answer else 1)
        self.follow(task["id"])

    def _clear(self, title: str, note: str) -> None:
        self.workers.cancel_group(self, "families")
        self.workers.cancel_group(self, "families-follow")
        self._answer = self._shown = self._wanted = self._ready = None
        self._grouping = []
        self._retried = False
        self.query_one("#families-search", Static).update(title)
        self.query_one("#families-groups", Static).update("")
        self.query_one("#families-page", Static).update("")
        self.query_one("#family-rows", DataTable).clear()
        self._show_note(note)

    @on(DataTable.HeaderSelected, "#family-rows")
    def _header_selected(self, event: DataTable.HeaderSelected) -> None:
        name = event.column_key.value
        if name not in FAMILY_SORTS or self._search is None:
            return
        self._sort_to(name)
        self.load_families(1)

    def _sort_to(self, name: str) -> None:
        if name == self._sort:
            self._order = "asc" if self._order == "desc" else "desc"
        else:
            self._sort = name

    @on(DataTable.RowSelected, "#family-rows")
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        if self._search is None or self._answer is None:
            return
        family = next(
            (
                item
                for item in self._answer["families"]
                if item["id"] == event.row_key.value
            ),
            None,
        )
        if family is not None:
            self.app.push_screen(FamilyScreen(self._search["id"], family, self._labels))

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action != "page":
            return True
        if self._answer is None:
            return None
        page = self._answer["page"] + parameters[0]
        return 1 <= page <= self._answer["total_pages"] or None

    def action_page(self, step: int) -> None:
        if self._answer is not None:
            self.load_families(self._answer["page"] + step)

    def action_sort_next(self) -> None:
        if self._search is None:
            return
        index = FAMILY_SORTS.index(self._sort)
        self._sort = FAMILY_SORTS[(index + 1) % len(FAMILY_SORTS)]
        self.load_families(1)

    def action_invert_order(self) -> None:
        if self._search is None:
            return
        self._order = "asc" if self._order == "desc" else "desc"
        self.load_families(1)

    def action_reload(self) -> None:
        if self._search is None:
            return
        self.load_families(self._answer["page"] if self._answer else 1)
        self.follow(self._search["id"])

    @work(exclusive=True, group="families")
    async def load_families(self, page: int) -> None:
        if self._search is None:
            return
        self._show_note(texts.LOADING)
        task_id = self._search["id"]
        request = (task_id, self._sort, self._order, page)
        self._wanted = request
        try:
            answer = await self.app.api_session.client.get(
                f"/searches/{task_id}/families",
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
        self._show_families(answer, request)

    def _show_families(self, answer: dict[str, Any], request: tuple[Any, ...]) -> None:
        table = self.query_one("#family-rows", DataTable)
        columns = family_columns(answer["families"], self._labels)
        if request != self._shown:
            self._shown = request
            left = table.scroll_x
            table.clear(columns=True)
            self._add_columns(table, columns)
            table.call_after_refresh(table.scroll_to, x=left, y=0, animate=False)
        rows = {
            family["id"]: family_row(family, columns) for family in answer["families"]
        }
        fill_table(table, rows, start=current_key(table))
        pages = f"{answer['page']}/{max(1, answer['total_pages'])}"
        facts = (
            f"{texts.PAGE}: {pages}",
            f"{texts.AREAS['families']}: {formats.number(answer['total_families'])}",
        )
        self.query_one("#families-page", Static).update("   ".join(facts))
        if answer["total_families"]:
            self._show_note("")
        else:
            self._refresh_empty_note()
        self.refresh_bindings()

    def _add_columns(self, table: DataTable, columns: list[tuple[str, str]]) -> None:
        arrow = "▲" if self._order == "asc" else "▼"
        for name, title in columns:
            sorted_by = name == self._sort
            table.add_column(f"{title} {arrow}" if sorted_by else title, key=name)

    def _refresh_empty_note(self) -> None:
        if self._answer is None or self._answer["total_families"]:
            return
        pending = any(item["state"] in PENDING_STATES for item in self._grouping)
        self._show_note(texts.FAMILIES_GROUPING if pending else texts.NO_FAMILIES)

    def _visible(self) -> bool:
        switcher = self.app.main_screen.query_one("#areas", ContentSwitcher)
        return switcher.current == "families"

    @work(exclusive=True, group="families-follow")
    async def follow(self, task_id: int) -> None:
        while self._search is not None and self._search["id"] == task_id:
            if not self._visible():
                return
            try:
                detail = await self.app.api_session.client.get(f"/jobs/{task_id}")
            except ApiRefusal as exc:
                if exc.code == "task_not_found":
                    return
                self._retried = True
            except Exception:
                self._retried = True
            else:
                if self._search is None or self._search["id"] != task_id:
                    return
                items = detail["families"]
                self._grouping = items
                self.query_one("#families-groups", Static).update(grouping_line(items))
                self._refresh_empty_note()
                ready = tuple(
                    sorted(
                        item["timeframe"] for item in items if item["state"] == "ready"
                    )
                )
                changed = self._ready is not None or self._retried
                if ready != self._ready:
                    self._ready = ready
                    if changed and self._answer is not None:
                        self.load_families(self._answer["page"])
                self._retried = False
                states = {item["state"] for item in items}
                if not states.intersection(PENDING_STATES):
                    return
                if (
                    not states.intersection(ACTIVE_STATES)
                    and detail["state"] in STOP_STATES
                ):
                    return
            await asyncio.sleep(FOLLOW_SECONDS)

    def _show_note(self, content: str) -> None:
        note = self.query_one("#families-note", Static)
        note.update(content)
        note.display = bool(content)
