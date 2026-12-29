import asyncio
import json
import shutil

import httpx
import pytest
from panel_support import (
    ROOT_DEFAULTS,
    api_over,
    run_panel,
    table_rows,
    wait_ready,
    wait_until,
)
from manage_support import sample_summary, subprocess_lock
from queue_support import INSTRUMENT, STRATEGY_NAME, make_api_project, result_folder
from results_multi import build_multi_project
from textual.widgets import DataTable

from strategy_lab.storage.queue.family_joins import claim_join
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import (
    change_state,
    get_task,
    update_task,
)
from strategy_lab.tui import app as panel_module
from strategy_lab.tui import dashboard, texts
from strategy_lab.tui.api.client import ApiClient
from strategy_lab.tui.app import SlabTui
from strategy_lab.tui.confirm import Confirm
from strategy_lab.tui.tables import current_key


class Controlled(httpx.AsyncBaseTransport):
    def __init__(self, inner):
        self.inner = inner
        self.requests = []
        self.refuse = False
        self.release = None
        self.waiting = False

    async def handle_async_request(self, request):
        path = request.url.path.removeprefix("/api/v1")
        self.requests.append((request.method, path))
        if request.method == "DELETE":
            self.waiting = True
            await self.release.wait()
            if self.refuse:
                return httpx.Response(
                    409,
                    json={
                        "code": "task_state_invalid",
                        "message": "Task 1 is not in a state that allows delete.",
                        "hint": "Choose another search.",
                    },
                )
        return await self.inner.handle_async_request(request)


@pytest.fixture
def panel(tmp_path, monkeypatch):
    monkeypatch.setattr(panel_module, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(dashboard, "ACTIVE_SECONDS", 0.05)
    monkeypatch.setattr(dashboard, "IDLE_SECONDS", 0.05)
    project, base_url = make_api_project(tmp_path)
    transport = Controlled(api_over(project.root))
    app = SlabTui(project.root, transport=transport)
    return project, base_url, transport, app


def ask(queue):
    project, base_url, transport, _ = queue
    client = ApiClient(base_url, transport)

    async def create():
        body = {"strategy": STRATEGY_NAME, "instrument": INSTRUMENT, "run": True}
        return (await client.post("/searches", body=body))["id"]

    return asyncio.run(create())


def selected(app):
    return current_key(app.main_screen.query_one("#queue", DataTable))


def test_refused_delete_keeps_the_reason_visible(panel):
    project, _, transport, app = panel
    task_id = ask(panel)

    async def scenario(pilot):
        transport.refuse = True
        transport.release = asyncio.Event()
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == str(task_id))
        await pilot.press("x")
        await wait_until(pilot, lambda: isinstance(app.screen, Confirm))
        await pilot.press("s")
        await wait_until(pilot, lambda: transport.waiting)
        subtitle = app.query_one("#queue-frame").border_subtitle
        assert str(subtitle) == texts.ACTION_RUNNING["delete"].format(id=task_id)
        transport.release.set()
        await wait_until(pilot, lambda: len(app._notifications) == 1)
        frame = app.query_one("#task-frame")
        reason = texts.ERRORS["task_state_invalid"]
        await wait_until(pilot, lambda: reason in str(frame.border_subtitle))
        await pilot.pause(0.3)
        assert reason in str(frame.border_subtitle)
        assert (
            str(table_rows(app, "#queue")[str(task_id)][2])
            == texts.TASK_STATES["queued"]
        )
        assert get_task(project.data_path, task_id) is not None

    run_panel(app, scenario)


def test_repeated_press_while_deleting_sends_one_request(panel):
    _, _, transport, app = panel
    task_id = ask(panel)

    async def scenario(pilot):
        transport.release = asyncio.Event()
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == str(task_id))
        await pilot.press("x")
        await wait_until(pilot, lambda: isinstance(app.screen, Confirm))
        await pilot.press("s")
        await wait_until(pilot, lambda: transport.waiting)
        for _ in range(3):
            await pilot.press("x")
            await pilot.pause(0.05)
        assert not isinstance(app.screen, Confirm)
        transport.release.set()
        await wait_until(pilot, lambda: not table_rows(app, "#queue"))
        deletes = [
            item
            for item in transport.requests
            if item == ("DELETE", f"/jobs/{task_id}")
        ]
        assert len(deletes) == 1
        assert get_task(panel[0].data_path, task_id) is None

    run_panel(app, scenario)


def test_running_family_join_refusal_explains_the_reason(panel, tmp_path):
    project, _, transport, app = panel
    task_id = ask(panel)
    relative = result_folder(project, task_id)
    update_task(
        project.data_path,
        task_id,
        result_folder=relative,
        family_timeframes=("M1",),
    )
    folder = project.data_path / relative
    (folder / "M1").mkdir(parents=True, exist_ok=True)
    (folder / "M1.families.json").write_text("{}\n", encoding="utf-8")
    start_round(
        project.data_path, task_id, 1, "M1:long:points:stop_multiple:no_signal_exit"
    )
    record_round_result(
        project.data_path,
        task_id,
        1,
        sample_summary("M1:long:points:stop_multiple:no_signal_exit"),
        attempt_date="2026-01-10",
        join_timeframe="M1",
    )
    assert change_state(project.data_path, task_id, "queued", "running")
    assert change_state(project.data_path, task_id, "running", "done")
    assert claim_join(project.data_path, task_id, "M1") is not None
    holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:

        async def scenario(pilot):
            transport.release = asyncio.Event()
            transport.release.set()
            await wait_ready(pilot)
            await wait_until(pilot, lambda: selected(app) == str(task_id))
            await pilot.press("x")
            await wait_until(pilot, lambda: isinstance(app.screen, Confirm))
            await pilot.press("s")
            frame = app.query_one("#task-frame")
            await wait_until(
                pilot, lambda: texts.JOIN_RUNNING in str(frame.border_subtitle)
            )
            await pilot.pause(0.2)
            assert texts.JOIN_RUNNING in str(frame.border_subtitle)
            message = next(iter(app._notifications)).message
            assert message == texts.ACTION_FAILED.format(
                id=task_id, problem=texts.JOIN_RUNNING
            )
            assert get_task(project.data_path, task_id) is not None

        run_panel(app, scenario)
    finally:
        holder.terminate()
        holder.wait(timeout=10)


def test_refusal_is_not_shown_under_another_search(panel):
    project, _, transport, app = panel
    first = ask(panel)
    second = ask(panel)

    async def scenario(pilot):
        transport.refuse = True
        transport.release = asyncio.Event()
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == str(second))
        await pilot.press("x")
        await wait_until(pilot, lambda: isinstance(app.screen, Confirm))
        await pilot.press("s")
        await wait_until(pilot, lambda: transport.waiting)
        app.query_one("#queue", DataTable).move_cursor(row=1)
        await wait_until(pilot, lambda: selected(app) == str(first))
        transport.release.set()
        await wait_until(pilot, lambda: len(app._notifications) == 1)
        reason = texts.ERRORS["task_state_invalid"]
        message = next(iter(app._notifications)).message
        assert message == texts.ACTION_FAILED.format(id=second, problem=reason)
        await pilot.pause(0.2)
        frame = app.query_one("#task-frame")
        assert reason not in str(frame.border_subtitle)
        assert get_task(project.data_path, second) is not None

    run_panel(app, scenario)


def test_finished_search_with_shown_lines_is_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(panel_module, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(dashboard, "ACTIVE_SECONDS", 0.05)
    monkeypatch.setattr(dashboard, "IDLE_SECONDS", 0.05)
    multi = build_multi_project(tmp_path)
    configs = multi.root / "configs"
    shutil.copyfile(ROOT_DEFAULTS / "api.json", configs / "defaults" / "api.json")
    (configs / "api.json").write_text(json.dumps({"port": 18765}), encoding="utf-8")
    task = get_task(multi.data_path, multi.task_id)
    folder = multi.data_path / task.result_folder
    app = SlabTui(multi.root, transport=api_over(multi.root))

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: selected(app) == str(multi.task_id))
        await wait_until(pilot, lambda: table_rows(app, "#best"))
        await pilot.press("x")
        await wait_until(pilot, lambda: isinstance(app.screen, Confirm))
        await pilot.press("s")
        await wait_until(pilot, lambda: not table_rows(app, "#queue"))
        assert get_task(multi.data_path, multi.task_id) is None
        assert not folder.exists()

    run_panel(app, scenario)
