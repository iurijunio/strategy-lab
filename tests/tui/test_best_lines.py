from panel_support import (
    api_over,
    brazilian,
    run_panel,
    shown,
    table_rows,
    wait_ready,
    wait_until,
)

from strategy_lab.tui import texts
from strategy_lab.tui.api.client import ApiClient
from strategy_lab.tui.app import SlabTui


def test_best_lines_have_the_numbers_of_the_api(finished):
    transport = api_over(finished.root)
    app = SlabTui(finished.root, transport=transport)

    async def scenario(pilot):
        client = ApiClient("http://127.0.0.1:18765", transport)
        path = f"/searches/{finished.task_id}/lines"
        lines = (await client.get(path, params={"page_size": 20}))["lines"]
        assert lines
        await wait_ready(pilot)
        await wait_until(pilot, lambda: table_rows(app, "#best"))
        rows = table_rows(app, "#best")
        assert list(rows) == [line["id"] for line in lines]
        for line in lines:
            sign = "+" if line["net"] > 0 else ""
            assert rows[line["id"]] == [
                line["timeframe"],
                texts.DIRECTIONS[line["direction"]],
                brazilian(line["median_fr"]),
                brazilian(line["best_fr"]),
                brazilian(line["trades"], 0),
                sign + brazilian(line["net"]),
                brazilian(line["drawdown"]),
            ]
        assert texts.TASK_STATES["done"] in shown(app, "#task")
        assert not app.query_one("#tests").display

    run_panel(app, scenario)
