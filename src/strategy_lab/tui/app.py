import asyncio
from pathlib import Path
from typing import Any

import httpx
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal
from textual.screen import Screen
from textual.widgets import Button, ContentSwitcher, Footer, OptionList, Static
from textual.widgets.option_list import Option

from strategy_lab.tui import texts
from strategy_lab.tui.api.address import api_base_url
from strategy_lab.tui.api.client import ApiClient, ApiRefusal
from strategy_lab.tui.api.session import ApiSession
from strategy_lab.tui.dashboard import Dashboard
from strategy_lab.tui.families.area import FamiliesArea
from strategy_lab.tui.lines import Lines
from strategy_lab.tui.new_search import NewSearch, SearchCreated
from strategy_lab.tui.problems import problem_text
from strategy_lab.tui.status import Status, status_line, usage_line
from strategy_lab.tui.theme import THEME

POLL_SECONDS = 3.0
WIDE_COLUMNS = 110
FULL_COLUMNS = 130


class SlabTui(App[None]):
    TITLE = texts.APP_NAME
    CSS_PATH = ["panel.tcss", "families/families.tcss"]
    ENABLE_COMMAND_PALETTE = False
    AUTO_FOCUS = "#queue"
    HORIZONTAL_BREAKPOINTS = [
        (0, "-narrow"),
        (WIDE_COLUMNS, "-wide"),
        (FULL_COLUMNS, "-full"),
    ]
    BINDINGS = [
        *(
            Binding(str(number), f"show_area('{area}')", title, show=False)
            for number, (area, title) in enumerate(texts.AREAS.items(), start=1)
        ),
        ("q", "quit", texts.QUIT),
    ]

    def __init__(
        self, root: Path, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        super().__init__()
        self.api_session = ApiSession(root, ApiClient(api_base_url(root), transport))
        self.api_status = Status()
        self.strategy_labels: dict[str, str] = {}
        self.parameter_labels: dict[str, dict[str, str]] = {}

    @property
    def main_screen(self) -> Screen:
        return self.screen_stack[0]

    def compose(self) -> ComposeResult:
        with Container(id="top"):
            yield Static(id="status")
            yield Static(id="usage")
        with Horizontal(id="notice"):
            yield Static(id="notice-text", markup=False)
            yield Button(texts.RETRY, id="retry", compact=True)
        with Container(id="body"):
            yield OptionList(
                *(
                    Option(f"{number} {title}", id=area)
                    for number, (area, title) in enumerate(texts.AREAS.items(), start=1)
                ),
                id="menu",
            )
            with ContentSwitcher(id="areas", initial="dashboard"):
                yield Dashboard(id="dashboard", classes="area")
                yield NewSearch(id="new_search", classes="area")
                yield Lines(id="lines", classes="area")
                yield FamiliesArea(id="families", classes="area")
        yield Footer()

    def on_mount(self) -> None:
        self.register_theme(THEME)
        self.theme = THEME.name
        self.query_one("#menu").border_title = texts.MENU_TITLE
        for area, title in texts.AREAS.items():
            self.query_one(f"#{area}").border_title = title
        self._show_status(self.api_status)
        self.open_session()
        self.watch_session()

    async def _shutdown(self) -> None:
        self.workers.cancel_all()
        await super()._shutdown()

    async def on_unmount(self) -> None:
        await self.api_session.client.close()

    def action_show_area(self, area: str) -> None:
        self.query_one("#areas", ContentSwitcher).current = area
        menu = self.query_one("#menu", OptionList)
        menu.highlighted = menu.get_option_index(area)
        if area == "new_search":
            self.query_one(NewSearch).open()
        elif area == "lines":
            self.query_one(Lines).open(self.query_one(Dashboard).selected_task)
        elif area == "families":
            self.query_one(FamiliesArea).open(self.query_one(Dashboard).selected_task)
        else:
            self.query_one(f"#{area}").focus()

    @on(SearchCreated)
    async def _search_created(self, event: SearchCreated) -> None:
        self.action_show_area("dashboard")
        await self.refresh_status()
        self.query_one(Dashboard).select_task(event.task_id)

    def action_help_quit(self) -> None:
        self.notify(texts.QUIT_HELP)

    @on(OptionList.OptionSelected, "#menu")
    def _menu_selected(self, event: OptionList.OptionSelected) -> None:
        self.action_show_area(event.option_id)

    @on(Button.Pressed, "#retry")
    def _retry_pressed(self) -> None:
        if self.api_status.worker_failed:
            self.open_worker()
        else:
            self.open_session()

    @work(exclusive=True, group="open")
    async def open_session(self) -> None:
        self._show_status(Status())
        try:
            await self.api_session.connect()
        except Exception as exc:
            self._show_status(Status(api="failed", problem=problem_text(exc)))
            self.main_screen.query_one("#retry").focus()
        else:
            await self.refresh_status()

    @work(exclusive=True, group="open")
    async def open_worker(self) -> None:
        try:
            await self.api_session.client.post("/worker")
        except Exception as exc:
            self.notify(problem_text(exc), severity="error", markup=False)
        await self.refresh_status()

    @work(group="watch")
    async def watch_session(self) -> None:
        while True:
            await asyncio.sleep(POLL_SECONDS)
            if self.api_status.api == "connecting":
                continue
            status = await self._read_status()
            if self.api_status.api == "connecting":
                continue
            if self.api_status.api == "failed" and status.api == "offline":
                continue
            self._show_status(status)

    async def refresh_status(self) -> None:
        self._show_status(await self._read_status())

    async def _read_status(self) -> Status:
        client = self.api_session.client
        platform = self.api_status.platform
        worker: dict[str, Any] = {}
        try:
            health = await client.health()
            platform = health.get("platform")
            worker = await client.get("/worker")
            if not self.strategy_labels:
                self._keep_labels(await client.get("/strategies"))
            tasks = (await client.get("/jobs"))["tasks"]
            usage = await self._read_usage()
        except ApiRefusal as exc:
            return Status(
                api="ready",
                platform=platform,
                worker=worker.get("state"),
                problem=problem_text(exc),
            )
        except Exception as exc:
            return Status(api="offline", platform=platform, problem=problem_text(exc))
        failure = _worker_failure(worker, tasks)
        restart = texts.RESTART_REQUIRED if health["restart_required"] else None
        return Status(
            api="ready",
            platform=platform,
            worker=worker["state"],
            problem=failure or restart,
            worker_failed=failure is not None,
            tasks=tasks,
            usage=usage,
        )

    async def _read_usage(self) -> dict[str, Any] | None:
        try:
            return await self.api_session.client.get("/usage")
        except ApiRefusal:
            return None

    def _keep_labels(self, answer: dict[str, Any]) -> None:
        items = answer["strategies"]
        self.strategy_labels = {item["name"]: item["label"] for item in items}
        self.parameter_labels = {
            item["name"]: item["parameter_labels"] for item in items
        }

    def _show_status(self, status: Status) -> None:
        self.api_status = status
        screen = self.main_screen
        screen.query_one("#status", Static).update(status_line(status))
        screen.query_one("#usage", Static).update(usage_line(status.usage))
        screen.query_one("#usage").display = status.usage is not None
        screen.query_one("#notice-text", Static).update(status.problem or "")
        screen.query_one("#retry").display = status.can_retry
        screen.query_one("#notice").display = status.problem is not None
        screen.set_class(status.is_old, "-old")
        if status.tasks is not None:
            screen.query_one(Dashboard).show_tasks(status.tasks)


def _worker_failure(worker: dict[str, Any], tasks: list[dict[str, Any]]) -> str | None:
    error = worker["last_error"]
    waiting = any(task["state"] == "queued" for task in tasks)
    if worker["state"] != "stopped" or error is None or not waiting:
        return None
    return texts.error_text(error["code"], error["message"])


def run_tui(root: Path) -> None:
    app = SlabTui(root)
    try:
        app.run()
    finally:
        asyncio.run(app.api_session.close())
