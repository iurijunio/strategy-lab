import asyncio

import pytest
from panel_support import (
    Edited,
    api_over,
    brazilian,
    run_panel,
    shown,
    table_rows,
    wait_ready,
    wait_until,
)
from textual.widgets import DataTable, Input, Select

from strategy_lab.tui import line_screen, lines, texts
from strategy_lab.tui.api.client import ApiClient
from strategy_lab.tui.app import SlabTui
from strategy_lab.tui.line_screen import LineScreen


@pytest.fixture
def panel(finished, monkeypatch):
    monkeypatch.setattr(lines, "PAGE_SIZE", 5)
    transport = Edited(api_over(finished.root))
    return finished, transport, SlabTui(finished.root, transport=transport)


async def ask(panel, **params):
    client = ApiClient("http://127.0.0.1:18765", panel[1])
    path = f"/searches/{panel[0].task_id}/lines"
    params = {"page_size": 5, **params}
    return await client.get(path, params=params, timeout=60)


def listed(app):
    return list(table_rows(app, "#line-rows"))


async def wait_lines(pilot, answer):
    ids = [line["id"] for line in answer["lines"]]
    await wait_until(pilot, lambda: listed(pilot.app) == ids)


async def open_area(pilot, panel):
    await wait_ready(pilot)
    await pilot.press("3")
    answer = await ask(panel)
    assert answer["total_pages"] > 1
    await wait_lines(pilot, answer)
    return answer


@pytest.mark.parametrize("width", [80, 150])
def test_pages_sort_and_open_by_keyboard(panel, monkeypatch, width):
    app = panel[2]

    async def scenario(pilot):
        first = await open_area(pilot, panel)
        assert app.query_one("#line-rows").has_focus
        assert texts.NOT_VALIDATED in shown(app, "#lines .not-validated")
        rows = table_rows(app, "#line-rows")
        for line in first["lines"]:
            sign = "+" if line["net"] > 0 else ""
            assert rows[line["id"]][:7] == [
                line["timeframe"],
                texts.DIRECTIONS[line["direction"]],
                brazilian(line["median_fr"]),
                brazilian(line["best_fr"]),
                brazilian(line["trades"], 0),
                sign + brazilian(line["net"]),
                brazilian(line["drawdown"]),
            ]
        await pilot.press("n")
        await wait_lines(pilot, await ask(panel, page=2))
        await pilot.press("b")
        await wait_lines(pilot, first)
        app.query_one("#sort", Select).focus()
        await pilot.press("enter")
        await pilot.pause(0.1)
        await pilot.press("down", "down", "enter")
        by_trades = await ask(panel, sort="trades")
        await wait_until(
            pilot, lambda: app.query_one("#sort", Select).value == "trades"
        )
        await wait_lines(pilot, by_trades)
        app.query_one("#ascending").focus()
        await pilot.press("space")
        await wait_lines(pilot, await ask(panel, sort="trades", order="asc"))
        app.query_one("#line-rows").focus()
        await pilot.press("enter")
        await wait_until(pilot, lambda: isinstance(app.screen, LineScreen))
        await pilot.press("escape")
        await wait_until(pilot, lambda: not isinstance(app.screen, LineScreen))

    run_panel(app, scenario, width)


def test_every_column_of_the_api_sorts_by_clicking_the_title(panel):
    app = panel[2]

    async def scenario(pilot):
        await open_area(pilot, panel)
        table = app.query_one("#line-rows", DataTable)
        names = [column.key.value for column in table.ordered_columns[:-1]]
        assert len(names) == 19

        async def click(name, order, arrow):
            column = next(c for c in table.ordered_columns if c.key.value == name)
            table.post_message(
                DataTable.HeaderSelected(table, column.key, 0, column.label)
            )
            await wait_until(pilot, lambda: _title(table, name).endswith(arrow))
            await wait_lines(pilot, await ask(panel, sort=name, order=order))

        for name in names:
            await click(name, "desc", "▼")
        await click(names[-1], "asc", "▲")

    run_panel(app, scenario)


def _title(table, name):
    columns = table.ordered_columns
    return next((str(c.label) for c in columns if c.key.value == name), "")


def test_filters_give_the_lines_of_the_api(panel):
    app = panel[2]
    typed = {
        "start_from": ("10:00", "10:00"),
        "end_until": ("17:00", "17:00"),
        "min_fr": ("0,5", 0.5),
        "min_trades": ("2", 2),
        "min_net": ("-100", -100),
    }

    async def scenario(pilot):
        first = await open_area(pilot, panel)
        for name, (text, value) in typed.items():
            app.query_one(f"#{name}").focus()
            await pilot.press(*text, "enter")
            answer = await ask(panel, **{name: value})
            await _wait_total(pilot, answer)
            await wait_lines(pilot, answer)
            app.query_one(f"#{name}", Input).value = ""
            await pilot.press("enter")
            await wait_lines(pilot, first)
        for name, value in (("timeframe", "M15"), ("direction", "long")):
            select = app.query_one(f"#{name}", Select)
            select.value = value
            answer = await ask(panel, **{name: value})
            assert answer["total_lines"] < first["total_lines"]
            await _wait_total(pilot, answer)
            await wait_lines(pilot, answer)
            select.clear()
            await _wait_total(pilot, first)
        for box, params in (
            ("sweep", {"sweep": "true"}),
            ("tue", {"weekdays": "tue"}),
        ):
            app.query_one(f"#{box}").focus()
            await pilot.press("space")
            answer = await ask(panel, **params)
            await _wait_total(pilot, answer)
            await wait_lines(pilot, answer)
            await pilot.press("space")
            await _wait_total(pilot, first)

    run_panel(app, scenario)


async def _wait_total(pilot, answer):
    total = brazilian(answer["total_lines"], 0)
    text = f"{texts.AREAS['lines']}: {total}   "
    await wait_until(pilot, lambda: text in shown(pilot.app, "#lines-page"))


@pytest.mark.parametrize(
    ("name", "text"), [("min_fr", "1.000"), ("min_trades", "x"), ("start_from", "25h")]
)
def test_refused_filter_is_marked_and_keeps_the_text(panel, name, text):
    app = panel[2]

    async def scenario(pilot):
        first = await open_area(pilot, panel)
        field = app.query_one(f"#{name}", Input)
        field.focus()
        await pilot.press(*text, "enter")
        await wait_until(pilot, lambda: field.has_class("-refused"))
        assert field.value == text
        assert shown(app, "#lines-note") == texts.FILTER_PROBLEM
        assert listed(app) == [line["id"] for line in first["lines"]]
        field.value = ""
        await pilot.press("enter")
        await wait_until(pilot, lambda: not field.has_class("-refused"))
        await wait_lines(pilot, first)

    run_panel(app, scenario)


def opened_answer(line, result="equal"):
    numbers = {name: line[name] for name in ("trades", "net", "drawdown", "best_fr")}
    trade = {
        "number": 1,
        "side": "short",
        "entry_time": "2021-03-18T14:05:00",
        "exit_time": "2021-03-18T14:37:00",
        "entry_price": 114250.0,
        "exit_price": 114705.0,
        "stop_price": 114705.0,
        "target_price": None,
        "exit_reason": "stop",
        "ambiguous": True,
        "gross": -91.0,
        "costs": 1.54,
        "net": -92.54,
        "mae": -455.0,
        "mfe": 0.0,
    }
    return {
        "line": line,
        "check": {
            "result": result,
            "code_changed": False,
            "stored": numbers,
            "recomputed": {**numbers, "trades": 987654},
        },
        "trades": [trade],
        "equity": [],
    }


def test_opened_line_can_be_left_while_calculating(panel, monkeypatch):
    app = panel[2]
    release = asyncio.Event()
    get = ApiClient.get

    async def scenario(pilot):
        first = await open_area(pilot, panel)
        line = first["lines"][0]

        async def slow(self, path, **options):
            if path.endswith(f"/lines/{line['id']}"):
                await release.wait()
                return opened_answer(line, "different")
            return await get(self, path, **options)

        monkeypatch.setattr(ApiClient, "get", slow)
        await pilot.press("enter")
        await wait_until(pilot, lambda: isinstance(app.screen, LineScreen))
        await pilot.pause(0.1)
        note = app.screen.query_one("#line-note")
        assert str(note.content) == texts.CALCULATING
        await pilot.press("escape")
        await wait_until(pilot, lambda: not isinstance(app.screen, LineScreen))
        assert app.query_one("#line-rows").has_focus
        release.set()
        await pilot.press("enter")
        await wait_until(pilot, lambda: isinstance(app.screen, LineScreen))
        table = app.screen.query_one("#trades", DataTable)
        await wait_until(pilot, lambda: table.row_count == 1)
        assert [str(cell) for cell in table.get_row("1")] == [
            "1",
            "venda",
            "18/03/2021 14:05",
            "18/03/2021 14:37",
            "114.250",
            "114.705",
            texts.EXIT_REASONS["stop"],
            "-92,54",
            "114.705",
            "-",
            "-91,00",
            "1,54",
            "-455",
            "0",
            "sim",
        ]
        check = app.screen.query_one("#line-check")
        assert check.display
        assert "987.654" in str(check.content)
        assert f"{texts.STORED} {line['trades']}," in str(check.content)

    run_panel(app, scenario)


def test_refused_opening_shows_the_reason(panel, monkeypatch):
    app = panel[2]
    monkeypatch.setattr(line_screen, "OPEN_SECONDS", 60)

    async def scenario(pilot):
        first = await open_area(pilot, panel)
        await app.push_screen(LineScreen(999, first["lines"][0], {}))
        note = app.screen.query_one("#line-note")
        await wait_until(
            pilot, lambda: str(note.content) == texts.ERRORS["task_not_found"]
        )

    run_panel(app, scenario)
