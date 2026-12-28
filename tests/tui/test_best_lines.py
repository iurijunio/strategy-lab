import json
import shutil

import pytest
from panel_support import (
    ROOT_DEFAULTS,
    api_over,
    run_panel,
    shown,
    table_rows,
    wait_ready,
    wait_until,
)
from results_multi import build_multi_project

from strategy_lab.tui import texts
from strategy_lab.tui.api.client import ApiClient
from strategy_lab.tui.app import SlabTui


@pytest.fixture(scope="session")
def finished(tmp_path_factory):
    multi = build_multi_project(tmp_path_factory.mktemp("panel-multi"))
    configs = multi.root / "configs"
    shutil.copyfile(ROOT_DEFAULTS / "api.json", configs / "defaults" / "api.json")
    (configs / "api.json").write_text(json.dumps({"port": 18765}), encoding="utf-8")
    return multi


def brazilian(value, places=2):
    whole, _, rest = f"{abs(value):.{places}f}".partition(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return ("-" if value < 0 else "") + ".".join(groups) + ("," + rest if rest else "")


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
