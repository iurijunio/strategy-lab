import json
import shutil

from job_support import make_project, make_task
from line_support import Quiet
from panel_support import (
    ROOT_DEFAULTS,
    api_over,
    brazilian,
    run_panel,
    table_rows,
    wait_ready,
    wait_until,
)
from textual.widgets import DataTable

from strategy_lab.jobs.prepare.signature import code_signature
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.tui.api.client import ApiClient
from strategy_lab.tui.app import SlabTui
from strategy_lab.tui.line_screen import LineScreen


def test_opened_line_has_the_numbers_of_the_api(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    run_worker(project.root, stream=Quiet(), signature=code_signature())
    configs = project.root / "configs"
    shutil.copyfile(ROOT_DEFAULTS / "api.json", configs / "defaults" / "api.json")
    (configs / "api.json").write_text(json.dumps({"port": 18767}), encoding="utf-8")
    transport = api_over(project.root)
    app = SlabTui(project.root, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: table_rows(app, "#best"))
        line_id = next(iter(table_rows(app, "#best")))
        app.query_one("#best").focus()
        await pilot.press("enter")
        await wait_until(pilot, lambda: isinstance(app.screen, LineScreen))
        table = app.screen.query_one("#trades", DataTable)
        await wait_until(pilot, lambda: table.row_count, seconds=120)
        client = ApiClient("http://127.0.0.1:18767", transport)
        path = f"/searches/{task.id}/lines/{line_id}"
        answer = await client.get(path, timeout=120)
        assert answer["check"]["result"] == "equal"
        assert not app.screen.query_one("#line-check").display
        facts = str(app.screen.query_one("#line-facts").content)
        assert brazilian(answer["line"]["drawdown"]) in facts
        assert "Período do canal" in facts
        assert table.row_count == len(answer["trades"])
        for trade in answer["trades"]:
            sign = "+" if trade["net"] > 0 else ""
            cells = [str(cell) for cell in table.get_row(str(trade["number"]))]
            assert cells[7] == sign + brazilian(trade["net"])
            assert cells[11] == brazilian(trade["costs"])

    run_panel(app, scenario)
