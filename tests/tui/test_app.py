import asyncio
import time

import httpx
import pytest
from textual.widgets import Button, ContentSwitcher, OptionList, Static

from strategy_lab.tui import app as panel_module
from strategy_lab.tui import texts
from strategy_lab.tui.api.address import api_base_url
from strategy_lab.tui.app import SlabTui, run_tui

HEALTH = {
    "status": "ok",
    "version": "1",
    "platform": "linux",
    "restart_required": False,
}
WORKER = {"state": "stopped", "started_at": None, "last_error": None}


class Switch(httpx.AsyncBaseTransport):
    def __init__(self, inner):
        self.inner = inner
        self.down = False

    async def handle_async_request(self, request):
        if self.down:
            raise httpx.ConnectError("down", request=request)
        return await self.inner.handle_async_request(request)


def fixed_answers(health=HEALTH, worker=WORKER, worker_status=200):
    def answer(request):
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json=health)
        return httpx.Response(worker_status, json=worker)

    return httpx.MockTransport(answer)


def shown(app, selector):
    return str(app.query_one(selector, Static).content)


async def wait_until(pilot, condition, seconds=60):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, shown(pilot.app, "#status")
        await pilot.pause(0.02)


def run_panel(app, scenario, width=150):
    async def run():
        async with app.run_test(size=(width, 40)) as pilot:
            await scenario(pilot)

    asyncio.run(run())


@pytest.mark.parametrize("width", [80, 150])
def test_status_bar_and_areas_by_keyboard(project, api_transport, width):
    app = SlabTui(project, transport=api_transport)

    async def scenario(pilot):
        await wait_until(
            pilot, lambda: texts.API_STATES["ready"] in shown(app, "#status")
        )
        status = shown(app, "#status")
        assert texts.DEVICE in status
        assert texts.WORKER_STATES["stopped"] in status
        assert not app.query_one("#notice").display
        areas = app.query_one("#areas", ContentSwitcher)
        assert areas.current == "dashboard"
        for key, area in (("2", "new_search"), ("3", "lines"), ("1", "dashboard")):
            await pilot.press(key)
            assert areas.current == area
            assert app.query_one(f"#{area}").has_focus_within
        app.query_one("#menu", OptionList).focus()
        await pilot.press("down", "enter")
        assert areas.current == "new_search"

    run_panel(app, scenario, width)


@pytest.mark.parametrize(("width", "stacked"), [(80, True), (150, False)])
def test_narrow_terminal_stacks_the_frames(project, width, stacked):
    app = SlabTui(project, transport=fixed_answers())

    async def scenario(pilot):
        await pilot.pause()
        menu = app.query_one("#menu").region
        areas = app.query_one("#areas").region
        assert (areas.y >= menu.bottom) == stacked
        assert (areas.x >= menu.right) == (not stacked)
        assert areas.right <= width
        assert areas.height >= 10

    run_panel(app, scenario, width)


def test_api_that_falls_is_reported_and_reconnected(
    project, api_transport, monkeypatch
):
    monkeypatch.setattr(panel_module, "POLL_SECONDS", 0.05)
    transport = Switch(api_transport)
    app = SlabTui(project, transport=transport)

    async def scenario(pilot):
        await wait_until(
            pilot, lambda: texts.API_STATES["ready"] in shown(app, "#status")
        )
        transport.down = True
        await wait_until(
            pilot, lambda: texts.API_STATES["offline"] in shown(app, "#status")
        )
        assert shown(app, "#notice-text") == texts.API_OFFLINE
        assert app.query_one("#notice").display
        assert app.screen.has_class("-offline")
        transport.down = False
        await wait_until(pilot, lambda: not app.query_one("#notice").display)
        assert texts.API_STATES["ready"] in shown(app, "#status")
        assert not app.screen.has_class("-offline")

    run_panel(app, scenario)


def test_port_of_another_program_can_be_tried_again(project, api_transport):
    transport = Switch(httpx.MockTransport(lambda _: httpx.Response(200, text="other")))
    app = SlabTui(project, transport=transport)

    async def scenario(pilot):
        await wait_until(pilot, lambda: app.query_one("#notice").display)
        assert shown(app, "#notice-text") == texts.ERRORS["api_port_in_use"]
        assert texts.API_STATES["failed"] in shown(app, "#status")
        await wait_until(pilot, lambda: app.query_one("#retry", Button).has_focus)
        transport.inner = api_transport
        await pilot.press("enter")
        await wait_until(pilot, lambda: not app.query_one("#notice").display)
        assert texts.API_STATES["ready"] in shown(app, "#status")
        await pilot.press("3")
        assert app.query_one("#areas", ContentSwitcher).current == "lines"

    run_panel(app, scenario)


class Broken(httpx.AsyncBaseTransport):
    async def handle_async_request(self, request):
        raise ValueError("unexpected")


def test_unexpected_error_while_opening_keeps_the_panel_open(project, api_transport):
    transport = Switch(Broken())
    app = SlabTui(project, transport=transport)

    async def scenario(pilot):
        await wait_until(pilot, lambda: app.query_one("#retry", Button).has_focus)
        assert shown(app, "#notice-text").startswith(texts.UNEXPECTED)
        assert texts.API_STATES["failed"] in shown(app, "#status")
        transport.inner = api_transport
        await pilot.press("enter")
        await wait_until(pilot, lambda: not app.query_one("#notice").display)
        assert texts.API_STATES["ready"] in shown(app, "#status")

    run_panel(app, scenario)


def test_unexpected_error_while_watching_keeps_the_panel_open(
    project, api_transport, monkeypatch
):
    monkeypatch.setattr(panel_module, "POLL_SECONDS", 0.05)
    transport = Switch(api_transport)
    app = SlabTui(project, transport=transport)

    async def scenario(pilot):
        await wait_until(
            pilot, lambda: texts.API_STATES["ready"] in shown(app, "#status")
        )
        transport.inner = Broken()
        await wait_until(pilot, lambda: app.query_one("#notice").display)
        assert shown(app, "#notice-text").startswith(texts.UNEXPECTED)
        transport.inner = api_transport
        await wait_until(pilot, lambda: not app.query_one("#notice").display)
        assert app.is_running

    run_panel(app, scenario)


def test_changed_code_asks_for_a_restart(project):
    health = {**HEALTH, "restart_required": True}
    app = SlabTui(project, transport=fixed_answers(health))

    async def scenario(pilot):
        await wait_until(pilot, lambda: app.query_one("#notice").display)
        assert shown(app, "#notice-text") == texts.RESTART_REQUIRED
        assert not app.query_one("#retry").display

    run_panel(app, scenario)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("internal_error", texts.ERRORS["internal_error"]),
        ("strange_code", "Original [message]."),
    ],
)
def test_refusal_shows_its_text_without_ending_the_panel(project, code, expected):
    refusal = {"code": code, "message": "Original [message].", "hint": ""}
    app = SlabTui(project, transport=fixed_answers(worker=refusal, worker_status=500))

    async def scenario(pilot):
        await wait_until(pilot, lambda: app.query_one("#notice").display)
        assert shown(app, "#notice-text") == expected
        assert texts.API_STATES["ready"] in shown(app, "#status")
        assert app.is_running

    run_panel(app, scenario)


def api_answers(project):
    try:
        with httpx.Client(trust_env=False, timeout=2) as client:
            return client.get(f"{api_base_url(project)}/api/v1/health").is_success
    except httpx.TransportError:
        return False


@pytest.mark.parametrize("crash", [False, True])
def test_panel_closes_the_api_it_opened(project, monkeypatch, crash):
    seen = []

    def run(app):
        async def scenario(pilot):
            await wait_until(
                pilot, lambda: texts.API_STATES["ready"] in shown(app, "#status")
            )
            seen.append(await asyncio.to_thread(api_answers, project))

        run_panel(app, scenario)
        if crash:
            raise RuntimeError("panel crashed")

    monkeypatch.setattr(SlabTui, "run", run)
    if crash:
        with pytest.raises(RuntimeError, match="panel crashed"):
            run_tui(project)
    else:
        run_tui(project)
    assert seen == [True]
    assert not api_answers(project)
