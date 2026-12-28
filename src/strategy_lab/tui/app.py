import asyncio
from pathlib import Path

import httpx
from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, VerticalScroll
from textual.widgets import Button, ContentSwitcher, Footer, OptionList, Static
from textual.widgets.option_list import Option

from strategy_lab.tui import texts
from strategy_lab.tui.api.address import api_base_url
from strategy_lab.tui.api.client import (
    ApiClient,
    ApiOffline,
    ApiRefusal,
    ApiUnexpected,
)
from strategy_lab.tui.api.session import ApiNotReady, ApiSession
from strategy_lab.tui.status import Status, status_line
from strategy_lab.tui.theme import THEME

POLL_SECONDS = 3.0
WIDE_COLUMNS = 110


class SlabTui(App[None]):
    TITLE = texts.APP_NAME
    CSS_PATH = "panel.tcss"
    ENABLE_COMMAND_PALETTE = False
    AUTO_FOCUS = "#dashboard"
    HORIZONTAL_BREAKPOINTS = [(0, "-narrow"), (WIDE_COLUMNS, "-wide")]
    BINDINGS = [
        *(
            (str(number), f"show_area('{area}')", title)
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

    def compose(self) -> ComposeResult:
        yield Static(id="status")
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
                for area, title in texts.AREAS.items():
                    with VerticalScroll(id=area, classes="area") as frame:
                        frame.border_title = title
                        yield Static(texts.AREA_PENDING)
        yield Footer()

    def on_mount(self) -> None:
        self.register_theme(THEME)
        self.theme = THEME.name
        self.query_one("#menu").border_title = texts.MENU_TITLE
        self._show_status(self.api_status)
        self.open_session()
        self.watch_session()

    async def on_unmount(self) -> None:
        await self.api_session.client.close()

    def action_show_area(self, area: str) -> None:
        self.query_one("#areas", ContentSwitcher).current = area
        menu = self.query_one("#menu", OptionList)
        menu.highlighted = menu.get_option_index(area)
        self.query_one(f"#{area}").focus()

    def action_help_quit(self) -> None:
        self.notify(texts.QUIT_HELP)

    @on(OptionList.OptionSelected, "#menu")
    def _menu_selected(self, event: OptionList.OptionSelected) -> None:
        self.action_show_area(event.option_id)

    @on(Button.Pressed, "#retry")
    def _retry_pressed(self) -> None:
        self.open_session()

    @work(exclusive=True, group="open")
    async def open_session(self) -> None:
        self._show_status(Status())
        try:
            await self.api_session.connect()
        except (ApiNotReady, ApiRefusal) as exc:
            self._show_failure(texts.error_text(exc.code, exc.message))
        except Exception as exc:
            self._show_failure(texts.unexpected_text(exc))
        else:
            self._show_status(await self._read_status())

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

    async def _read_status(self) -> Status:
        client = self.api_session.client
        platform = self.api_status.platform
        try:
            health = await client.health()
            platform = health.get("platform")
            worker = await client.get("/worker")
        except (ApiOffline, ApiUnexpected):
            return Status(api="offline", platform=platform, problem=texts.API_OFFLINE)
        except ApiRefusal as exc:
            problem = texts.error_text(exc.code, exc.message)
            return Status(api="ready", platform=platform, problem=problem)
        except Exception as exc:
            problem = texts.unexpected_text(exc)
            return Status(api="offline", platform=platform, problem=problem)
        return Status(
            api="ready",
            platform=platform,
            worker=worker.get("state"),
            problem=texts.RESTART_REQUIRED if health["restart_required"] else None,
        )

    def _show_failure(self, problem: str) -> None:
        self._show_status(Status(api="failed", problem=problem))
        self.query_one("#retry").focus()

    def _show_status(self, status: Status) -> None:
        self.api_status = status
        self.query_one("#status", Static).update(status_line(status))
        self.query_one("#notice-text", Static).update(status.problem or "")
        self.query_one("#retry").display = status.can_retry
        self.query_one("#notice").display = status.problem is not None
        self.screen.set_class(status.api == "offline", "-offline")


def run_tui(root: Path) -> None:
    app = SlabTui(root)
    try:
        app.run()
    finally:
        asyncio.run(app.api_session.close())
