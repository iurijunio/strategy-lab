import asyncio
import json
import shutil

import httpx
import pytest
from panel_support import (
    ROOT_DEFAULTS,
    Edited,
    api_over,
    brazilian,
    run_panel,
    shown,
    table_rows,
    wait_ready,
    wait_until,
)
from api_families_project import make_family_project
from textual.widgets import DataTable

import strategy_lab.jobs.manage.results
from strategy_lab.jobs.state.worker_lock import worker_session
from strategy_lab.storage.queue.family_joins import (
    claim_join,
    mark_join_ready,
    requeue_family_joins,
)
from strategy_lab.storage.queue.tasks import create_task, get_task
from strategy_lab.tui import app as panel_module, dashboard, texts
from strategy_lab.tui.api.client import ApiClient
from strategy_lab.tui.app import SlabTui
from strategy_lab.tui.dashboard import Dashboard
from strategy_lab.tui.families import area as families_area
from strategy_lab.tui.families.screen import FamilyScreen
from strategy_lab.tui.line_screen import LineScreen

BASE_URL = "http://127.0.0.1:18800"


def _build(tmp_path, monkeypatch, states=None):
    project = make_family_project(tmp_path, monkeypatch, states=states)
    configs = project.root / "configs"
    shutil.copyfile(ROOT_DEFAULTS / "api.json", configs / "defaults" / "api.json")
    (configs / "api.json").write_text(json.dumps({"host": "127.0.0.1", "port": 18800}))
    monkeypatch.setattr(panel_module, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(dashboard, "ACTIVE_SECONDS", 0.05)
    monkeypatch.setattr(dashboard, "IDLE_SECONDS", 0.05)
    monkeypatch.setattr(families_area, "FOLLOW_SECONDS", 0.05)
    return project


_rows = lambda app: table_rows(app, "#family-rows")


def _modal_rows(app, selector):
    table = app.screen.query_one(selector, DataTable)
    return {
        row.key.value: [str(c) for c in table.get_row(row.key)]
        for row in table.ordered_rows
    }


def _ready_m5(project):
    data, task = project.data_path, project.task_id
    with worker_session(data):
        requeue_family_joins(data, task, ["M5"], min_equal_trades=0.7)
        assert claim_join(data, task, "M5") is not None
        document = project.docs["M5"]
        return mark_join_ready(
            data,
            task,
            "M5",
            line_count=document["line_count"],
            family_count=len(document["families"]),
            min_equal_trades=0.7,
        )


def _has_arrow(table, prefix, arrow):
    return any(
        str(column.label).startswith(prefix) and str(column.label).endswith(arrow)
        for column in table.columns.values()
    )


def test_list_and_opened_family_match_the_api(tmp_path, monkeypatch):
    project = _build(tmp_path, monkeypatch)
    transport = api_over(project.root)
    app = SlabTui(project.root, transport=transport)
    client = ApiClient(BASE_URL, transport)
    path = f"/searches/{project.task_id}/families"
    params = {"sort": "median_fr", "order": "desc", "page": 1, "page_size": 50}
    families = asyncio.run(client.get(path, params=params))
    family = families["families"][0]
    lines = asyncio.run(client.get(f"{path}/{family['id']}/lines", params=params))

    async def scenario(pilot):
        await wait_ready(pilot)
        await pilot.press("4")
        await wait_until(pilot, lambda: bool(_rows(app)))
        rows = _rows(app)
        assert list(rows) == [item["id"] for item in families["families"]]
        for item in families["families"]:
            assert rows[item["id"]][:5] == [
                item["id"],
                item["timeframe"],
                brazilian(item["lines"], 0),
                brazilian(item["median_fr"], 2),
                brazilian(item["best_fr"], 2),
            ]
        await pilot.press("enter")
        await wait_until(pilot, lambda: isinstance(app.screen, FamilyScreen))
        await wait_until(pilot, lambda: bool(_modal_rows(app, "#family-lines")))
        opened = _modal_rows(app, "#family-lines")
        assert list(opened) == [line["id"] for line in lines["lines"]]
        for line in lines["lines"]:
            sign = "+" if line["net"] > 0 else ""
            assert opened[line["id"]][:7] == [
                line["timeframe"],
                texts.DIRECTIONS[line["direction"]],
                brazilian(line["median_fr"], 2),
                brazilian(line["best_fr"], 2),
                brazilian(line["trades"], 0),
                sign + brazilian(line["net"], 2),
                brazilian(line["drawdown"], 2),
            ]

    run_panel(app, scenario)


class Slow(httpx.AsyncBaseTransport):
    def __init__(self, inner, path):
        self.inner, self.path = inner, path
        self.started, self.release = asyncio.Event(), asyncio.Event()
        self.held, self.requests = True, []

    async def handle_async_request(self, request):
        path = request.url.path.removeprefix("/api/v1")
        self.requests.append((request.method, path))
        if request.method == "GET" and path == self.path and self.held:
            self.held = False
            self.started.set()
            await self.release.wait()
        return await self.inner.handle_async_request(request)


def test_late_answer_of_another_search_never_shows(tmp_path, monkeypatch):
    project = _build(tmp_path, monkeypatch)
    first = get_task(project.data_path, project.task_id)
    second = create_task(
        project.data_path,
        first.type,
        first.strategy,
        first.instrument,
        configuration=first.configuration,
        code_signature=first.code_signature,
        holdout_cut=first.holdout_cut,
        candle_signature=first.candle_signature,
        total_rounds=first.total_rounds,
        result_folder=first.result_folder,
        request=first.request,
        click_configuration=first.click_configuration,
        run_requested=False,
    )
    transport = Slow(api_over(project.root), f"/searches/{project.task_id}/families")
    app = SlabTui(project.root, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: str(second.id) in table_rows(app, "#queue"))
        dashboard_widget = app.query_one("#dashboard", Dashboard)
        dashboard_widget.select_task(project.task_id)
        await wait_until(
            pilot, lambda: dashboard_widget.selected_task["id"] == project.task_id
        )
        await pilot.press("4")
        await wait_until(pilot, lambda: transport.started.is_set())
        dashboard_widget.select_task(second.id)
        await wait_until(
            pilot, lambda: dashboard_widget.selected_task["id"] == second.id
        )
        await pilot.press("4")
        await wait_until(
            pilot,
            lambda: ("GET", f"/searches/{second.id}/families") in transport.requests,
        )
        await wait_until(
            pilot, lambda: shown(app, "#families-note") == texts.NO_FAMILIES
        )
        transport.release.set()
        await pilot.pause(0.2)
        assert not _rows(app)
        assert shown(app, "#families-note") == texts.NO_FAMILIES

    run_panel(app, scenario)


def test_ready_timeframe_reloads_the_list(tmp_path, monkeypatch):
    project = _build(tmp_path, monkeypatch, states={"M1": "ready", "M5": "waiting"})
    app = SlabTui(project.root, transport=api_over(project.root))
    m1 = len(project.docs["M1"]["families"])
    total = m1 + len(project.docs["M5"]["families"])

    async def scenario(pilot):
        await wait_ready(pilot)
        await pilot.press("4")
        await wait_until(pilot, lambda: len(_rows(app)) == m1)
        assert all(key.startswith("M1-") for key in _rows(app))
        waiting = texts.GROUPING_STATES["waiting"]
        await wait_until(pilot, lambda: waiting in shown(app, "#families-groups"))
        assert await asyncio.to_thread(_ready_m5, project)
        await wait_until(pilot, lambda: len(_rows(app)) == total)
        assert any(key.startswith("M5-") for key in _rows(app))

    run_panel(app, scenario)


class Failing(httpx.AsyncBaseTransport):
    def __init__(self, inner, path):
        self.inner, self.path, self.fail = inner, path, True
        self.failed = asyncio.Event()

    async def handle_async_request(self, request):
        path = request.url.path.removeprefix("/api/v1")
        if self.fail and request.method == "GET" and path == self.path:
            self.failed.set()
            return httpx.Response(500, json={"code": "internal_error", "message": "x"})
        return await self.inner.handle_async_request(request)


def test_job_failure_retries_until_the_list_reloads(tmp_path, monkeypatch):
    project = _build(tmp_path, monkeypatch, states={"M1": "ready", "M5": "waiting"})
    m1 = len(project.docs["M1"]["families"])
    total = m1 + len(project.docs["M5"]["families"])
    transport = Failing(api_over(project.root), f"/jobs/{project.task_id}")
    app = SlabTui(project.root, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        await pilot.press("4")
        await wait_until(pilot, lambda: len(_rows(app)) == m1)
        await wait_until(pilot, lambda: transport.failed.is_set())
        assert await asyncio.to_thread(_ready_m5, project)
        transport.fail = False
        await wait_until(pilot, lambda: len(_rows(app)) == total)

    run_panel(app, scenario)


def test_paused_task_with_queued_join_keeps_following(tmp_path, monkeypatch):
    project = _build(tmp_path, monkeypatch, states={"M1": "ready", "M5": "queued"})
    m1 = len(project.docs["M1"]["families"])
    total = m1 + len(project.docs["M5"]["families"])
    transport = Edited(api_over(project.root))
    transport.edits[f"/jobs/{project.task_id}"] = lambda payload: payload.update(
        state="paused"
    )
    app = SlabTui(project.root, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        await pilot.press("4")
        await wait_until(pilot, lambda: len(_rows(app)) == m1)
        queued = texts.GROUPING_STATES["queued"]
        await wait_until(pilot, lambda: queued in shown(app, "#families-groups"))
        assert await asyncio.to_thread(_ready_m5, project)
        await wait_until(pilot, lambda: len(_rows(app)) == total)

    run_panel(app, scenario)


@pytest.mark.parametrize("width", [80, 150])
def test_keyboard_flow_at_width(tmp_path, monkeypatch, width):
    project = _build(tmp_path, monkeypatch)
    app = SlabTui(project.root, transport=api_over(project.root))

    async def scenario(pilot):
        await wait_ready(pilot)
        await pilot.press("4")
        await wait_until(pilot, lambda: bool(_rows(app)))
        table = app.query_one("#family-rows", DataTable)
        assert _has_arrow(table, "", "▼")
        await pilot.press("o")
        timeframe = texts.FAMILY_COLUMNS["timeframe"]
        await wait_until(pilot, lambda: _has_arrow(table, timeframe, "▼"))
        await pilot.press("d")
        await wait_until(pilot, lambda: _has_arrow(table, timeframe, "▲"))
        await pilot.press("enter")
        await wait_until(pilot, lambda: isinstance(app.screen, FamilyScreen))
        await wait_until(pilot, lambda: bool(_modal_rows(app, "#family-lines")))
        await pilot.press("enter")
        await wait_until(pilot, lambda: isinstance(app.screen, LineScreen))
        await pilot.press("escape")
        await wait_until(pilot, lambda: isinstance(app.screen, FamilyScreen))
        await pilot.press("escape")
        await wait_until(
            pilot, lambda: not isinstance(app.screen, (FamilyScreen, LineScreen))
        )

    run_panel(app, scenario, width=width)
