import dataclasses
import json
from types import SimpleNamespace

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
from textual.widgets import Button, Input, Select, SelectionList

from strategy_lab import strategies as strategy_registry
from strategy_lab.tui import new_search, texts
from strategy_lab.tui.app import SlabTui
from strategy_lab.tui.range_rows import RangeRow, typed_value


@pytest.fixture
def panel(tmp_path, monkeypatch):
    monkeypatch.setattr(new_search, "PLAN_DELAY", 0.05)
    project, _ = make_api_project(tmp_path)
    transport = Edited(api_over(project.root))
    return project, transport, SlabTui(project.root, transport=transport)


def configs(project):
    folder = project.root / "configs"
    return {path: path.read_bytes() for path in folder.rglob("*.json")}


def planned(app):
    return not app.query_one("#start", Button).disabled


def rows(app):
    return {
        (row.parameter, row.scope): row for row in app.query(RangeRow) if row.display
    }


async def open_form(pilot):
    await wait_ready(pilot)
    await pilot.press("2")
    await wait_until(pilot, lambda: planned(pilot.app))


async def type_in(pilot, widget, text):
    widget.focus()
    await pilot.pause()
    await pilot.press("home", "shift+end", *text)


def marks_shown(app):
    segments = [s for strip in app.screen._compositor.render_strips() for s in strip]
    return sum(s.text == "X" and s.style.color != s.style.bgcolor for s in segments)


def test_only_marked_boxes_show_a_sign(panel):
    _, _, app = panel

    async def scenario(pilot):
        await open_form(pilot)
        marks = [app.query_one(f"#{name}") for name in ("timeframes", "directions")]
        marked = sum(len(item.selected) for item in marks)
        assert marks_shown(app) == marked
        box = rows(app)[("offset_ticks", "default")].part("test_zero")
        assert not box.value
        box.focus()
        await pilot.press("space")
        await wait_until(pilot, lambda: marks_shown(app) == marked + 1)

    run_panel(app, scenario)


@pytest.mark.parametrize("width", [80, 150])
def test_search_with_a_changed_range_by_keyboard(panel, width):
    project, transport, app = panel
    before = configs(project)

    async def scenario(pilot):
        await open_form(pilot)
        assert app.query_one("#strategy", Select).has_focus
        assert f"{texts.PLAN_ROUNDS}: 1" in shown(app, "#plan")
        row = rows(app)[("channel_period", "default")]
        assert "Período do canal" in str(row.query("Static").first().content)
        await type_in(pilot, row.part("to"), "4")
        combinations = f"{texts.PLAN_COMBINATIONS}: 18"
        await wait_until(pilot, lambda: combinations in shown(app, "#plan"))
        assert planned(app)
        for _ in range(30):
            if app.query_one("#start", Button).has_focus:
                break
            await pilot.press("tab")
        await pilot.press("enter")
        await wait_until(pilot, lambda: "1" in table_rows(app, "#queue"))
        await wait_until(pilot, lambda: app.query_one("#areas").current == "dashboard")
        client = app.api_session.client
        request = (await client.get("/jobs/1"))["request"]
        ranges = request["changes"][f"strategies/{STRATEGY_NAME}"]["instruments"]
        assert ranges[INSTRUMENT]["channel_period"]["default"]["to"] == 4
        assert list(request["changes"]) == [f"strategies/{STRATEGY_NAME}"]
        assert table_rows(app, "#queue")["1"][2] == texts.TASK_STATES["queued"]

    run_panel(app, scenario, width)
    assert configs(project) == before


def test_store_only_and_unchanged_form_sends_no_changes(panel):
    _, _, app = panel

    async def scenario(pilot):
        await open_form(pilot)
        app.query_one("#store").focus()
        await pilot.press("enter")
        await wait_until(pilot, lambda: "1" in table_rows(app, "#queue"))
        assert table_rows(app, "#queue")["1"][2] == texts.STORED_ONLY
        assert (await app.api_session.client.get("/jobs/1"))["request"]["changes"] == {}

    run_panel(app, scenario)


def test_refused_range_is_marked_and_keeps_what_was_typed(panel):
    _, _, app = panel

    async def scenario(pilot):
        await open_form(pilot)
        field = rows(app)[("channel_period", "default")].part("from")
        await type_in(pilot, field, "1.000")
        await wait_until(pilot, lambda: field.has_class("-refused"))
        assert field.value == "1.000"
        assert shown(app, "#search-problem") == texts.FIELD_PROBLEMS["range"]
        assert not planned(app)
        await type_in(pilot, field, "2")
        await wait_until(pilot, lambda: planned(app))
        assert not field.has_class("-refused")
        assert shown(app, "#search-problem") == ""

    run_panel(app, scenario)


def test_marks_choose_timeframes_and_directions(panel):
    project, _, app = panel
    path = (
        project.root / "configs" / "defaults" / "strategies" / f"{STRATEGY_NAME}.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    own = data["instruments"][INSTRUMENT]["channel_period"]
    own["M5"] = {**own["default"], "to": 3}
    path.write_text(json.dumps(data), encoding="utf-8")

    async def scenario(pilot):
        await open_form(pilot)
        assert ("channel_period", "M5") not in rows(app)
        timeframes = app.query_one("#timeframes", SelectionList)
        assert [item.value for item in timeframes.options] == ["M1", "M5"]
        assert timeframes.selected == ["M1"]
        timeframes.focus()
        timeframes.highlighted = 1
        await pilot.press("space")
        await wait_until(pilot, lambda: ("channel_period", "M5") in rows(app))
        await wait_until(
            pilot, lambda: f"{texts.PLAN_ROUNDS}: 2" in shown(app, "#plan")
        )
        timeframes.highlighted = 0
        await pilot.press("space")
        await wait_until(pilot, lambda: ("channel_period", "default") not in rows(app))
        assert ("offset_ticks", "default") in rows(app)
        directions = app.query_one("#directions", SelectionList)
        directions.deselect_all()
        await wait_until(pilot, lambda: directions.has_class("-refused"))
        assert shown(app, "#search-problem") == texts.FIELD_PROBLEMS["directions"]

    run_panel(app, scenario)


def test_instrument_without_ranges_blocks_the_start(panel):
    project, _, app = panel
    folder = project.root / "configs" / "defaults" / "instruments"
    sheet = json.loads((folder / f"{INSTRUMENT}.json").read_text(encoding="utf-8"))
    sheet["source_folder"] = "BETA"
    (folder / "beta.json").write_text(json.dumps(sheet), encoding="utf-8")

    async def scenario(pilot):
        await open_form(pilot)
        app.query_one("#instrument", Select).value = "beta"
        await wait_until(
            pilot, lambda: shown(app, "#search-problem") == texts.NO_RANGES
        )
        assert not planned(app)
        assert not app.query_one("#form").display
        app.query_one("#instrument", Select).value = INSTRUMENT
        await wait_until(pilot, lambda: planned(app))

    run_panel(app, scenario)


def test_blank_instrument_blocks_the_plan_without_crashing(panel):
    _, _, app = panel

    async def scenario(pilot):
        await open_form(pilot)
        app.query_one("#instrument", Select).value = Select.NULL
        await pilot.pause(0.1)
        await pilot.press("1")
        await pilot.press("2")
        await pilot.pause(0.2)
        assert app.is_running
        assert not app.query_one("#form").display
        assert shown(app, "#search-problem") == ""
        assert not planned(app)
        await pilot.press("enter")
        await pilot.pause(0.2)
        assert not table_rows(app, "#queue")
        app.query_one("#instrument", Select).value = INSTRUMENT
        await wait_until(pilot, lambda: planned(app))
        assert app.query_one("#form").display

    run_panel(app, scenario)


def test_new_strategy_appears_with_its_parameters(panel, monkeypatch):
    project, _, app = panel
    real = strategy_registry.get_declaration(STRATEGY_NAME)
    speed = dataclasses.replace(real.params[0], name="speed", label="Velocidade")
    fake = dataclasses.replace(
        real, name="fictitious", label="Estratégia fictícia", params=(speed,)
    )
    modules = list(strategy_registry._modules())
    monkeypatch.setattr(
        strategy_registry,
        "_modules",
        lambda: [*modules, SimpleNamespace(declaration=fake)],
    )
    folder = project.root / "configs" / "defaults" / "strategies"
    data = json.loads((folder / f"{STRATEGY_NAME}.json").read_text(encoding="utf-8"))
    item = data["instruments"][INSTRUMENT]
    data["instruments"][INSTRUMENT] = {"speed": item["channel_period"]}
    (folder / "fictitious.json").write_text(json.dumps(data), encoding="utf-8")

    async def scenario(pilot):
        await open_form(pilot)
        app.query_one("#strategy", Select).value = "fictitious"
        await wait_until(pilot, lambda: list(rows(app)) == [("speed", "default")])
        row = rows(app)[("speed", "default")]
        assert "Velocidade" in str(row.query("Static").first().content)
        assert [field.value for field in row.query(Input)] == ["2", "2", "1"]
        await wait_until(pilot, lambda: planned(app))

    run_panel(app, scenario)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("5", 5),
        (" -3 ", -3),
        ("0,5", 0.5),
        ("10%", "10%"),
        ("2,5 %", "2.5%"),
        ("1.000", "1.000"),
        ("", ""),
    ],
)
def test_typed_values(text, value):
    result = typed_value(text)
    assert (result, type(result)) == (value, type(value))
