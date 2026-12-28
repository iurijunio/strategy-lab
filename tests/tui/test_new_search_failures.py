import asyncio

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
from queue_support import make_api_project
from textual.widgets import Button

from strategy_lab.tui import new_search, texts
from strategy_lab.tui.api.client import ApiClient, ApiOffline, ApiRefusal
from strategy_lab.tui.app import SlabTui
from strategy_lab.tui.range_rows import RangeRow


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(new_search, "PLAN_DELAY", 0.05)
    project, _ = make_api_project(tmp_path)
    return SlabTui(project.root, transport=Edited(api_over(project.root)))


def planned(app):
    return not app.query_one("#start", Button).disabled


def test_edit_during_the_creation_does_not_create_twice(app, monkeypatch):
    post = ApiClient.post
    release = asyncio.Event()
    sent = []

    async def slow(self, path, **options):
        if path == "/searches":
            sent.append(options["body"])
            await release.wait()
        return await post(self, path, **options)

    monkeypatch.setattr(ApiClient, "post", slow)

    async def scenario(pilot):
        await wait_ready(pilot)
        await pilot.press("2")
        await wait_until(pilot, lambda: planned(app))
        app.query_one("#store").focus()
        await pilot.press("enter")
        await wait_until(pilot, lambda: sent)
        field = app.query(RangeRow).first().part("to")
        field.focus()
        await pilot.press("end", "9", "1", "2")
        await pilot.pause(0.5)
        assert not planned(app)
        assert shown(app, "#search-problem") == texts.CREATING
        release.set()
        await wait_until(pilot, lambda: table_rows(app, "#queue"))
        await pilot.press("2")
        await wait_until(pilot, lambda: planned(app))
        assert len(sent) == 1
        assert not app.query_one("#form").disabled

    run_panel(app, scenario)


@pytest.mark.parametrize("path", ["/config", "/searches/plan"])
def test_opening_the_area_again_retries_what_failed(app, monkeypatch, path):
    originals = {"get": ApiClient.get, "post": ApiClient.post}
    failing = [path]

    def replace(name):
        async def request(self, asked, **options):
            if asked in failing:
                raise ApiOffline("down")
            return await originals[name](self, asked, **options)

        monkeypatch.setattr(ApiClient, name, request)

    replace("get")
    replace("post")

    async def scenario(pilot):
        await wait_ready(pilot)
        await pilot.press("2")
        await wait_until(
            pilot, lambda: shown(app, "#search-problem") == texts.API_OFFLINE
        )
        failing.clear()
        await pilot.press("1", "2")
        await wait_until(pilot, lambda: planned(app))
        assert shown(app, "#search-problem") == ""

    run_panel(app, scenario)


@pytest.mark.parametrize("code", ["config_unknown_field", "config_invalid_value"])
def test_refusal_of_another_field_is_in_portuguese(app, monkeypatch, code):
    async def refuse(self, path, **options):
        raise ApiRefusal(code, "English message", field="bogus")

    monkeypatch.setattr(ApiClient, "post", refuse)

    async def scenario(pilot):
        await wait_ready(pilot)
        await pilot.press("2")
        expected = f"{texts.ERRORS[code]} (bogus)"
        await wait_until(pilot, lambda: shown(app, "#search-problem") == expected)
        assert not planned(app)

    run_panel(app, scenario)
