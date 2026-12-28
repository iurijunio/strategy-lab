import httpx
import pytest
from panel_support import Edited, run_panel, shown, wait_ready, wait_until

from strategy_lab.tui.app import SlabTui


def answer_with(project_cpu, device_cpu):
    def edit(payload):
        payload["project"] = {"memory_mb": 1536, "cpu_percent": project_cpu}
        payload["device"] = {
            "memory_mb": 8294,
            "total_memory_mb": 16282,
            "cpu_percent": device_cpu,
        }

    return edit


@pytest.mark.parametrize("width", [80, 115, 150])
def test_top_shows_the_usage_of_the_api(project, api_transport, width):
    transport = Edited(api_transport)
    transport.edits = {"/usage": answer_with(12.3, 30.0)}
    app = SlabTui(project, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: shown(app, "#usage") != "")
        assert shown(app, "#usage") == (
            "strategy-lab: 1.536 MB, CPU 12,3%   Sistema: 8,1/15,9 GB, CPU 30,0%"
        )
        await wait_until(pilot, lambda: app.query_one("#usage").region.height > 0)
        status = app.query_one("#status").region
        usage = app.query_one("#usage").region
        assert (status.height, usage.height) == (1, 1)
        assert usage.right <= width
        assert (usage.y > status.y) == (width < 150)

    run_panel(app, scenario, width)


def test_missing_cpu_is_a_dash(project, api_transport):
    transport = Edited(api_transport)
    transport.edits = {"/usage": answer_with(None, None)}
    app = SlabTui(project, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: shown(app, "#usage") != "")
        assert shown(app, "#usage").count("CPU -") == 2

    run_panel(app, scenario)


def test_missing_memory_is_a_dash(project, api_transport):
    def nothing(payload):
        for part in payload.values():
            part.update(dict.fromkeys(part))

    transport = Edited(api_transport)
    transport.edits = {"/usage": nothing}
    app = SlabTui(project, transport=transport)

    async def scenario(pilot):
        await wait_ready(pilot)
        await wait_until(pilot, lambda: shown(app, "#usage") != "")
        assert shown(app, "#usage") == "strategy-lab: -, CPU -   Sistema: -, CPU -"

    run_panel(app, scenario)


class WithoutUsage(httpx.AsyncBaseTransport):
    def __init__(self, inner):
        self.inner = inner

    async def handle_async_request(self, request):
        if request.url.path.endswith("/usage"):
            refusal = {"code": "route_not_found", "message": "No route.", "hint": ""}
            return httpx.Response(404, json=refusal)
        return await self.inner.handle_async_request(request)


def test_refused_usage_does_not_hide_the_queue(project, api_transport):
    app = SlabTui(project, transport=WithoutUsage(api_transport))

    async def scenario(pilot):
        await wait_ready(pilot)
        assert shown(app, "#usage") == ""
        assert not app.query_one("#notice").display
        assert app.api_status.tasks == []

    run_panel(app, scenario)
