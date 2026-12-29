import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

import httpx
from queue_support import (
    INSTRUMENT,
    STRATEGY_NAME,
    TWO_ROUNDS,
    make_api_project,
    wait_until,
)

from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.tasks import get_task
from strategy_lab.tui import texts
from strategy_lab.tui.app import SlabTui, run_tui


def api_answers(base_url):
    try:
        return httpx.get(f"{base_url}/api/v1/health", trust_env=False).is_success
    except httpx.TransportError:
        return False


def test_search_finishes_after_the_panel_closes_its_api(tmp_path, monkeypatch):
    project, base_url = make_api_project(tmp_path, strategy=TWO_ROUNDS)
    created = []

    def run(app):
        async def scenario():
            async with app.run_test(size=(150, 40)) as pilot:
                client = app.api_session.client
                while texts.API_STATES["ready"] not in str(
                    app.query_one("#status").content
                ):
                    await pilot.pause(0.05)
                assert app.api_session.opened_here
                body = {
                    "strategy": STRATEGY_NAME,
                    "instrument": INSTRUMENT,
                    "run": True,
                }
                task_id = (await client.post("/searches", body=body))["id"]
                created.append(task_id)
                while (await client.get(f"/jobs/{task_id}"))["state"] != "running":
                    await pilot.pause(0.05)

        asyncio.run(asyncio.wait_for(scenario(), timeout=120))

    monkeypatch.setattr(SlabTui, "run", run)
    with file_lock(project.data_path / "import.lock"):
        run_tui(project.root)
        assert not api_answers(base_url)
        assert get_task(project.data_path, created[0]).state == "running"
    wait_until(
        lambda: get_task(project.data_path, created[0]).state == "done", timeout=180
    )
