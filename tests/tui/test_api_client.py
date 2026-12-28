import asyncio
import json

import httpx
import pytest

from strategy_lab.tui.api.address import api_base_url
from strategy_lab.tui.api.client import (
    ApiClient,
    ApiOffline,
    ApiRefusal,
    ApiUnexpected,
)


def call(client, action):
    async def run():
        try:
            return await action(client)
        finally:
            await client.close()

    return asyncio.run(run())


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", "http://127.0.0.1:9000"),
        ("localhost", "http://localhost:9000"),
        ("::1", "http://[::1]:9000"),
    ],
)
def test_address_comes_from_the_api_configuration(project, host, expected):
    path = project / "configs" / "api.json"
    path.write_text(json.dumps({"host": host, "port": 9000}), encoding="utf-8")
    assert api_base_url(project) == expected


def test_reads_from_the_real_api(project, api_transport):
    client = ApiClient(api_base_url(project), transport=api_transport)
    health = call(client, lambda api: api.health())
    assert health["status"] == "ok"
    assert health["restart_required"] is False


def test_write_is_accepted_by_the_protection(project, api_transport):
    client = ApiClient(api_base_url(project), transport=api_transport)
    call(
        client,
        lambda api: api.patch(
            "/config", params={"name": "search"}, body={"changes": {"batch_size": 108}}
        ),
    )
    saved = json.loads((project / "configs" / "search.json").read_text("utf-8"))
    assert saved["batch_size"] == 108


def test_refusal_keeps_code_message_and_field(project, api_transport):
    client = ApiClient(api_base_url(project), transport=api_transport)
    with pytest.raises(ApiRefusal) as caught:
        call(
            client,
            lambda api: api.patch(
                "/config",
                params={"name": "search"},
                body={"changes": {"directions": ["sideways"]}},
            ),
        )
    assert caught.value.code == "config_invalid_value"
    assert caught.value.message
    assert "directions" in caught.value.field


def test_closed_api_is_offline(project):
    client = ApiClient(api_base_url(project))
    with pytest.raises(ApiOffline):
        call(client, lambda api: api.health())


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, text="<html></html>"),
        httpx.Response(200, json={"hello": "world"}),
        httpx.Response(200, json=[]),
        httpx.Response(404, text="missing"),
    ],
)
def test_another_program_is_not_our_api(answer):
    client = ApiClient(
        "http://127.0.0.1:9000", transport=httpx.MockTransport(lambda request: answer)
    )
    with pytest.raises(ApiUnexpected):
        call(client, lambda api: api.health())
