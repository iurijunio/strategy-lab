import asyncio
from typing import Any

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Container, Vertical, VerticalScroll
from textual.widgets import DataTable, ProgressBar, Static

from strategy_lab.tui import formats, texts, theme
from strategy_lab.tui.api.client import ApiRefusal
from strategy_lab.tui.confirm import Confirm
from strategy_lab.tui.line_screen import LineScreen
from strategy_lab.tui.problems import problem_text
from strategy_lab.tui.tables import current_key, fill_table

ACTIVE_SECONDS = 1.0
IDLE_SECONDS = 3.0
LINES_SECONDS = 120.0
BEST_LINES = 20
ACTIVE_STATES = ("queued", "running")
ALLOWED = {
    "queued": ("pause", "cancel", "delete"),
    "running": ("pause", "cancel"),
    "paused": ("resume", "cancel", "delete"),
    "failed": ("resume", "delete"),
    "done": ("delete",),
    "cancelled": ("delete",),
}


class Dashboard(VerticalScroll):
    BINDINGS = [
        ("i", "task('start')", texts.ACTIONS["start"]),
        ("p", "task('pause')", texts.ACTIONS["pause"]),
        ("r", "task('resume')", texts.ACTIONS["resume"]),
        ("c", "task('cancel')", texts.ACTIONS["cancel"]),
        ("x", "task('delete')", texts.ACTIONS["delete"]),
    ]

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self._tasks: dict[str, dict[str, Any]] = {}
        self._selected: str | None = None
        self._loaded_rounds: int | None = None
        self._best: dict[str, dict[str, Any]] = {}
        self._busy = False
        self._allowed: list[bool | None] = []
        self._action_problem: Text | str = ""

    def compose(self) -> ComposeResult:
        with Vertical(id="task-frame", classes="frame") as frame:
            frame.border_title = texts.SELECTED_SEARCH
            yield Static(id="task")
            yield ProgressBar(id="tests", show_eta=False)
        with Container(id="tables"):
            with Vertical(id="queue-frame", classes="frame") as frame:
                frame.border_title = texts.QUEUE
                yield Static(id="queue-note", markup=False)
                yield DataTable(id="queue", cursor_type="row")
            with Vertical(id="best-frame", classes="frame") as frame:
                frame.border_title = texts.BEST_LINES
                yield Static(id="best-note", markup=False)
                yield DataTable(id="best", cursor_type="row")

    def on_mount(self) -> None:
        self.query_one("#queue", DataTable).add_columns(*texts.QUEUE_COLUMNS)
        self.query_one("#best", DataTable).add_columns(*texts.BEST_COLUMNS)
        self._show_task(None)
        self._show_best([], "")
        self._show_note("#queue-note", "")

    def on_focus(self) -> None:
        self.query_one("#queue").focus()

    @property
    def selected_task(self) -> dict[str, Any] | None:
        return self._tasks.get(self._selected or "")

    def show_tasks(self, tasks: list[dict[str, Any]]) -> None:
        newest_first = sorted(tasks, key=lambda task: task["id"], reverse=True)
        self._tasks = {str(task["id"]): task for task in newest_first}
        running = (key for key, task in self._tasks.items() if _is_running(task))
        table = self.query_one("#queue", DataTable)
        rows = {key: _queue_row(task) for key, task in self._tasks.items()}
        fill_table(table, rows, start=next(running, None))
        self._show_note("#queue-note", "" if tasks else texts.NO_SEARCH)
        self._select(current_key(table))
        self._refresh_actions()

    def select_task(self, task_id: int) -> None:
        if str(task_id) in self._tasks:
            table = self.query_one("#queue", DataTable)
            table.move_cursor(row=list(self._tasks).index(str(task_id)))

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action != "task":
            return True
        task = self.selected_task
        if task is None:
            return None
        if parameters[0] == "start":
            return _is_stored(task) or None
        return parameters[0] in ALLOWED.get(task["state"], ()) or None

    def _refresh_actions(self) -> None:
        allowed = [self.check_action("task", (name,)) for name in texts.ACTIONS]
        if allowed != self._allowed:
            self._allowed = allowed
            self.refresh_bindings()

    @on(DataTable.RowHighlighted, "#queue")
    def _row_changed(self) -> None:
        self._select(current_key(self.query_one("#queue", DataTable)))

    @on(DataTable.RowSelected, "#best")
    def _line_selected(self, event: DataTable.RowSelected) -> None:
        task, line = self.selected_task, self._best.get(event.row_key.value)
        if task and line:
            labels = self.app.parameter_labels.get(task["strategy"], {})
            self.app.push_screen(LineScreen(task["id"], line, labels))

    def _select(self, key: str | None) -> None:
        if key == self._selected:
            return
        self._selected = key
        self._action_problem = ""
        self._loaded_rounds = None
        self.workers.cancel_group(self, "task")
        self.workers.cancel_group(self, "best")
        self._show_task(self._tasks.get(key or ""))
        self._show_best([], "")
        self._refresh_actions()
        if key is not None:
            self.follow_task(key)

    @work(exclusive=True, group="task")
    async def follow_task(self, key: str) -> None:
        client = self.app.api_session.client
        while True:
            try:
                task = await client.get(f"/jobs/{key}")
            except Exception as exc:
                self._show_task_problem(exc)
                await asyncio.sleep(IDLE_SECONDS)
                continue
            self._tasks[key] = task
            self._show_task(task)
            self._refresh_actions()
            if task["rounds_done"] != self._loaded_rounds:
                self._loaded_rounds = task["rounds_done"]
                self.load_best(key)
            active = task["state"] in ACTIVE_STATES
            await asyncio.sleep(ACTIVE_SECONDS if active else IDLE_SECONDS)

    @work(exclusive=True, group="best")
    async def load_best(self, key: str) -> None:
        if not self.query_one("#best", DataTable).row_count:
            self._show_best([], texts.LOADING)
        try:
            answer = await self.app.api_session.client.get(
                f"/searches/{key}/lines",
                params={"page_size": BEST_LINES},
                timeout=LINES_SECONDS,
            )
        except Exception as exc:
            self._loaded_rounds = None
            self._show_note("#best-note", problem_text(exc))
            return
        note = "" if answer["lines"] else texts.NO_LINES
        self._show_best(answer["lines"], note)

    @work(group="action")
    async def action_task(self, name: str) -> None:
        key = self._selected
        if key is None or self._busy:
            return
        self._busy = True
        try:
            question = texts.QUESTIONS.get(name)
            confirm = Confirm(question.format(id=key)) if question else None
            if confirm and not await self.app.push_screen_wait(confirm):
                return
            self._set_action_problem("")
            frame = self.query_one("#queue-frame")
            frame.border_subtitle = texts.ACTION_RUNNING[name].format(id=key)
            try:
                await self._send(name, key)
            except Exception as exc:
                problem = problem_text(exc)
                if self._selected == key:
                    self._set_action_problem(problem)
                notice = texts.ACTION_FAILED.format(id=key, problem=problem)
                self.app.notify(notice, severity="error", markup=False)
            finally:
                frame.border_subtitle = ""
            await self.app.refresh_status()
        finally:
            self._busy = False
        if self._selected == key:
            self.follow_task(key)

    async def _send(self, name: str, key: str) -> None:
        client = self.app.api_session.client
        if name == "delete":
            await client.delete(f"/jobs/{key}")
        elif name == "start":
            await client.post("/worker")
        else:
            answer = await client.post(f"/jobs/{key}/{name}")
            if answer["pending"] and name == "pause":
                self.app.notify(texts.PAUSE_WAITS)

    def _show_task_problem(self, error: Exception) -> None:
        if isinstance(error, ApiRefusal) and error.code != "task_not_found":
            problem = Text(problem_text(error), style=theme.LOSS)
            self.query_one("#task-frame").border_subtitle = problem

    def _set_action_problem(self, problem: str) -> None:
        self._action_problem = Text(problem, style=theme.LOSS) if problem else ""
        self.query_one("#task-frame").border_subtitle = self._action_problem

    def _show_task(self, task: dict[str, Any] | None) -> None:
        labels = self.app.strategy_labels
        content = Text(texts.NO_SELECTION) if task is None else _summary(task, labels)
        self.query_one("#task", Static).update(content)
        self.query_one("#task-frame").border_subtitle = self._action_problem
        bar = self.query_one("#tests", ProgressBar)
        total = task["max_tests_per_round"] if task else None
        tests = task["current_tests"] if task else None
        bar.display = bool(total) and tests is not None
        if bar.display:
            bar.update(total=total, progress=tests)

    def _show_best(self, lines: list[dict[str, Any]], note: str) -> None:
        self._best = {line["id"]: line for line in lines}
        rows = {key: _best_row(line) for key, line in self._best.items()}
        fill_table(self.query_one("#best", DataTable), rows)
        self._show_note("#best-note", note)

    def _show_note(self, selector: str, text: str) -> None:
        note = self.query_one(selector, Static)
        note.update(text)
        note.display = bool(text)


def _is_running(task: dict[str, Any]) -> bool:
    return task["state"] == "running"


def _is_stored(task: dict[str, Any]) -> bool:
    return task["state"] == "queued" and not task["run_requested"]


def _queue_row(task: dict[str, Any]) -> tuple[Text, ...]:
    return (
        Text(f"#{task['id']}"),
        Text(task["instrument"].upper()),
        formats.task_state(task),
        Text(formats.rounds(task), justify="right"),
        Text(", ".join(task["timeframes"] or ())),
    )


def _best_row(line: dict[str, Any]) -> tuple[Text, ...]:
    return (
        Text(line["timeframe"]),
        formats.direction(line["direction"]),
        formats.right(line["median_fr"], 2),
        formats.right(line["best_fr"], 2),
        formats.right(line["trades"]),
        formats.signed(line["net"]),
        formats.right(line["drawdown"], 2),
    )


def _summary(task: dict[str, Any], labels: dict[str, str]) -> Text:
    strategy = labels.get(task["strategy"], task["strategy"])
    title = [strategy, task["instrument"].upper(), ", ".join(task["timeframes"] or ())]
    facts = [f"{texts.ROUNDS_DONE}: {formats.rounds(task)}"]
    if task["current_round"] is not None:
        facts.append(f"{texts.CURRENT_ROUND}: {formats.number(task['current_round'])}")
    if task["current_tests"] is not None:
        tests = formats.number(task["current_tests"])
        limit = formats.number(task["max_tests_per_round"])
        facts.append(f"{texts.TESTS}: {tests}/{limit}")
    if task["find_count"] is not None:
        facts.append(f"{texts.FINDS}: {formats.number(task['find_count'])}")
    facts.append(f"{texts.ELAPSED}: {formats.duration(task['elapsed_seconds'])}")
    content = Text.assemble(
        (f"#{task['id']}  ", "bold"),
        (" · ".join(part for part in title if part), "bold"),
        "   ",
        formats.task_state(task),
        "\n" + "   ".join(facts),
    )
    if task["failure_code"]:
        reason = texts.error_text(task["failure_code"], task["failure_message"] or "")
        content.append(f"\n{reason}", style=theme.LOSS)
    return content
