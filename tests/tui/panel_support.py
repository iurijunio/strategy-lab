import asyncio
import json
import sys
import time
from pathlib import Path

import httpx
from textual.widgets import DataTable, Static

from strategy_lab.api.app import create_app
from strategy_lab.config.paths import project_root
from strategy_lab.tui import texts

ROOT_DEFAULTS = project_root() / "configs" / "defaults"

for folder in ("api", "jobs"):
    path = str(Path(__file__).resolve().parents[1] / folder)
    if path not in sys.path:
        sys.path.insert(0, path)


class IdleWorker:
    pid = 0

    def is_alive(self):
        return True

    def exit_result(self):
        return None

    def stop(self):
        pass


def api_over(root):
    app = create_app(root, allowed_origins=(), worker_opener=lambda _: IdleWorker())
    return httpx.ASGITransport(app=app)


class Edited(httpx.AsyncBaseTransport):
    def __init__(self, inner):
        self.inner = inner
        self.edits = {}
        self.requests = []

    async def handle_async_request(self, request):
        path = request.url.path.removeprefix("/api/v1")
        self.requests.append((request.method, path))
        response = await self.inner.handle_async_request(request)
        edit = self.edits.get(path)
        if edit is None or request.method != "GET":
            return response
        payload = json.loads(await response.aread())
        edit(payload)
        return httpx.Response(response.status_code, json=payload)


def shown(app, selector):
    return str(app.main_screen.query_one(selector, Static).content)


def table_rows(app, selector):
    table = app.main_screen.query_one(selector, DataTable)
    return {
        row.key.value: [str(cell) for cell in table.get_row(row.key)]
        for row in table.ordered_rows
    }


def brazilian(value, places=2):
    whole, _, rest = f"{abs(value):.{places}f}".partition(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return ("-" if value < 0 else "") + ".".join(groups) + ("," + rest if rest else "")


async def wait_until(pilot, condition, seconds=30):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, shown(pilot.app, "#status")
        assert pilot.app.is_running
        await pilot.pause(0.02)


async def wait_ready(pilot):
    ready = texts.API_STATES["ready"]
    await wait_until(pilot, lambda: ready in shown(pilot.app, "#status"))


def run_panel(app, scenario, width=150):
    async def run():
        async with app.run_test(size=(width, 40)) as pilot:
            await scenario(pilot)

    asyncio.run(run())
