import asyncio
import sqlite3

import pytest
from panel_support import (
    Edited,
    api_over,
    run_panel,
    shown,
    table_rows,
    wait_ready,
    wait_until,
)
from queue_support import INSTRUMENT, STRATEGY_NAME, make_api_project
from textual.widgets import DataTable, ProgressBar
from textual.widgets._footer import FooterKey

from strategy_lab.storage.queue.tasks import get_task
from strategy_lab.tui import app as panel_module
from strategy_lab.tui import dashboard, texts, theme
from strategy_lab.tui.api.client import ApiClient
from strategy_lab.tui.app import SlabTui
from strategy_lab.tui.confirm import Confirm
from strategy_lab.tui.tables import current_key


@pytest.fixture
def queue(tmp_path, monkeypatch):
    monkeypatch.setattr(panel_module, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(dashboard, "ACTIVE_SECONDS", 0.05)
    monkeypatch.setattr(dashboard, "IDLE_SECONDS", 0.05)
    project, base_url = make_api_project(tmp_path)
    return project, base_url, Edited(api_over(project.root))


async def ask(queue, count=1, run=True):
    client = ApiClient(queue[1], queue[2])
    body = {"strategy": STRATEGY_NAME, "instrument": INSTRUMENT, "run": run}
    return [(await client.post("/searches", body=body))["id"] for _ in range(count)]


def set_running(payload):
    task = payload["tasks"][0] if "tasks" in payload else payload
    if task["id"] == 1:
        task.update(
            state="running",
            current_round=2,
            rounds_done=0,
            current_tests=41200,
            max_tests_per_round=100000,
            find_count=512,
            elapsed_seconds=260.4,
        )


def state(queue, task_id):
    task = get_task(queue[0].data_path, task_id)
    return task and task.state


def selected(app):
    return current_key(app.main_screen.query_one("#queue", DataTable))


def test_running_search_is_selected_with_its_numbers(queue):
    transport = queue[2]
    transport.edits = {"/jobs": set_running, "/jobs/1": set_running}
    asyncio.run(ask(queue, count=3))
    app = SlabTui(queue[0].root, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: "41.200" in shown(app, "#task"))
        assert selected(app) == "1"
        text = shown(app, "#task")
        assert "Rompimento de canal" in text
        assert texts.TASK_STATES["running"] in text
        assert f"{texts.FINDS}: 512" in text
        assert f"{texts.ELAPSED}: 4 min 20 s" in text
        bar = app.query_one("#tests", ProgressBar)
        assert bar.display
        assert (bar.progress, bar.total) == (41200, 100000)
        assert list(table_rows(app, "#queue")) == ["3", "2", "1"]

    run_panel(app, scenario)


def test_refresh_keeps_selection_and_position(queue):
    asyncio.run(ask(queue, count=30))
    app = SlabTui(queue[0].root, transport=queue[2])

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == "30")
        table = app.query_one("#queue", DataTable)
        await pilot.press("ctrl+end")
        await wait_until(pilot, lambda: selected(app) == "1")
        await pilot.pause(0.2)
        distance = table.cursor_row - table.scroll_y
        assert table.scroll_y > 0
        await ask(queue, count=2)
        await wait_until(pilot, lambda: table.row_count == 32)
        await pilot.pause(0.2)
        assert selected(app) == "1"
        assert table.cursor_row - table.scroll_y == distance
        assert "#1 " in shown(app, "#task")

    run_panel(app, scenario)


@pytest.mark.parametrize("width", [80, 150])
def test_pause_and_resume_work_without_confirmation(queue, width):
    asyncio.run(ask(queue))
    app = SlabTui(queue[0].root, transport=queue[2])

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == "1")
        await pilot.press("p")
        await wait_until(pilot, lambda: state(queue, 1) == "paused")
        await wait_until(
            pilot,
            lambda: table_rows(app, "#queue")["1"][2] == texts.TASK_STATES["paused"],
        )
        await pilot.press("r")
        await wait_until(pilot, lambda: state(queue, 1) == "queued")

    run_panel(app, scenario, width)


@pytest.mark.parametrize("width", [80, 150])
@pytest.mark.parametrize(("key", "after"), [("c", "cancelled"), ("x", None)])
def test_cancel_and_delete_need_confirmation(queue, key, after, width):
    asyncio.run(ask(queue))
    app = SlabTui(queue[0].root, transport=queue[2])

    async def answer(pilot, reply):
        await pilot.press(key)
        await wait_until(pilot, lambda: isinstance(app.screen, Confirm))
        await pilot.pause(0.2)
        await pilot.press(reply)
        await wait_until(pilot, lambda: not isinstance(app.screen, Confirm))

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == "1")
        for reply in ("enter", "escape", "n"):
            await answer(pilot, reply)
            await pilot.pause(0.1)
            assert state(queue, 1) == "queued"
        await answer(pilot, "s")
        await wait_until(pilot, lambda: state(queue, 1) == after)
        if after is None:
            await wait_until(pilot, lambda: not table_rows(app, "#queue"))
            assert shown(app, "#queue-note") == texts.NO_SEARCH
            assert shown(app, "#task") == texts.NO_SELECTION

    run_panel(app, scenario, width)


def test_footer_is_rebuilt_only_when_the_actions_change(queue):
    asyncio.run(ask(queue))
    app = SlabTui(queue[0].root, transport=queue[2])

    def keys():
        return {key.action: key for key in app.screen.query(FooterKey)}

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == "1")
        await pilot.pause(0.3)
        before, asked = keys(), len(queue[2].requests)
        await wait_until(pilot, lambda: len(queue[2].requests) > asked + 40)
        assert before and keys() == before
        assert before["task('resume')"].has_class("-disabled")
        await pilot.press("p")
        await wait_until(pilot, lambda: state(queue, 1) == "paused")
        await wait_until(
            pilot, lambda: not keys()["task('resume')"].has_class("-disabled")
        )

    run_panel(app, scenario)


def test_stored_search_can_be_started(queue):
    asyncio.run(ask(queue, run=False))
    app = SlabTui(queue[0].root, transport=queue[2])

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == "1")
        assert table_rows(app, "#queue")["1"][2] == texts.STORED_ONLY
        await pilot.press("i")
        await wait_until(
            pilot,
            lambda: table_rows(app, "#queue")["1"][2] == texts.TASK_STATES["queued"],
        )
        assert ("POST", "/worker") in queue[2].requests

    run_panel(app, scenario)


def test_worker_that_failed_can_be_opened_again(queue):
    def failed(payload):
        payload.update(
            state="stopped",
            last_error={"code": "worker_start_failed", "message": "no"},
        )

    transport = queue[2]
    transport.edits = {"/worker": failed}
    app = SlabTui(queue[0].root, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        assert not app.query_one("#notice").display
        await ask(queue)
        await wait_until(pilot, lambda: app.query_one("#notice").display)
        assert shown(app, "#notice-text") == texts.ERRORS["worker_start_failed"]
        transport.edits = {}
        app.query_one("#retry").focus()
        await pilot.press("enter")
        await wait_until(pilot, lambda: not app.query_one("#notice").display)
        assert ("POST", "/worker") in transport.requests

    run_panel(app, scenario)


def test_refused_action_shows_the_reason(queue):
    transport = queue[2]
    transport.edits = {
        "/jobs": lambda payload: payload["tasks"][0].update(state="paused")
    }
    transport.edits["/jobs/1"] = lambda payload: payload.update(state="paused")
    asyncio.run(ask(queue))
    app = SlabTui(queue[0].root, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == "1")
        await pilot.press("r")
        await wait_until(pilot, lambda: len(app._notifications) == 1)
        message = next(iter(app._notifications)).message
        assert message == texts.ACTION_FAILED.format(
            id=1, problem=texts.ERRORS["task_state_invalid"]
        )
        assert app.is_running

    run_panel(app, scenario)


def test_damaged_task_keeps_the_old_data_marked_as_old(queue):
    asyncio.run(ask(queue))
    app = SlabTui(queue[0].root, transport=queue[2])

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == "1")
        summary = shown(app, "#task")
        with sqlite3.connect(queue[0].data_path / "slab.db") as connection:
            connection.execute("UPDATE tasks SET configuration_json = '{bad'")
        connection.close()
        await wait_until(pilot, lambda: app.screen.has_class("-old"))
        assert shown(app, "#notice-text") == texts.ERRORS["schema_invalid"]
        subtitle = app.query_one("#task-frame")
        await wait_until(pilot, lambda: bool(subtitle.border_subtitle))
        assert shown(app, "#task") == summary
        assert list(table_rows(app, "#queue")) == ["1"]

    run_panel(app, scenario)


def test_unknown_state_does_not_end_the_panel(queue):
    asyncio.run(ask(queue))
    transport = queue[2]
    transport.edits = {
        "/jobs": lambda payload: payload["tasks"][0].update(state="strange"),
        "/jobs/1": lambda payload: payload.update(state="strange"),
    }
    app = SlabTui(queue[0].root, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: "strange" in shown(app, "#task"))
        await pilot.press("p", "x")
        assert table_rows(app, "#queue")["1"][2] == "strange"

    run_panel(app, scenario)


@pytest.mark.parametrize(
    ("name", "color"),
    [
        ("queued", theme.MUTED),
        ("running", theme.RUNNING),
        ("paused", theme.WARNING),
        ("done", theme.PROFIT),
        ("failed", theme.LOSS),
        ("cancelled", theme.MUTED),
    ],
)
def test_each_state_has_its_color_and_text(name, color):
    task = {"state": name, "pending_request": None, "run_requested": True}
    cell = dashboard.formats.task_state(task)
    assert str(cell) == texts.TASK_STATES[name]
    assert cell.style == color
