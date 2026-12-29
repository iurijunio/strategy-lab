import asyncio
import json
import socket

import pytest

from strategy_lab.tui.api.address import api_base_url
from strategy_lab.tui.api.client import ApiClient, ApiOffline
from strategy_lab.tui.api.process import open_api
from strategy_lab.tui.api.session import ApiNotReady, ApiSession


def is_open(root):
    async def probe():
        client = ApiClient(api_base_url(root))
        try:
            return (await client.health())["status"] == "ok"
        except ApiOffline:
            return False
        finally:
            await client.close()

    return asyncio.run(probe())


async def with_session(root, action):
    client = ApiClient(api_base_url(root))
    session = ApiSession(root, client)
    try:
        return await action(session)
    finally:
        await session.close()
        await client.close()


def port_of(root):
    return json.loads((root / "configs" / "api.json").read_text("utf-8"))["port"]


def test_opens_a_closed_api_and_closes_it(project):
    async def use(session):
        health = await session.connect()
        return health["status"], session.opened_here

    assert asyncio.run(with_session(project, use)) == ("ok", True)
    assert not is_open(project)


def test_leaves_an_already_open_api_open(project):
    outside = open_api(project)
    try:

        async def wait(session):
            while True:
                try:
                    return await session.client.health()
                except ApiOffline:
                    assert outside.is_alive()
                    await asyncio.sleep(0.1)

        async def use(session):
            await session.connect()
            return session.opened_here

        asyncio.run(with_session(project, wait))
        assert asyncio.run(with_session(project, use)) is False
        assert is_open(project)
    finally:
        outside.close()
    assert not is_open(project)


def test_port_taken_by_another_program_can_be_tried_again(project):
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

    async def use(session):
        try:
            with pytest.raises(ApiNotReady) as caught:
                await session.connect()
        finally:
            holder.close()
        health = await session.connect()
        return caught.value.code, health["status"]

    try:
        holder.bind(("127.0.0.1", port_of(project)))
        holder.listen(1)
        assert asyncio.run(with_session(project, use)) == ("api_port_in_use", "ok")
    finally:
        holder.close()
    assert not is_open(project)


@pytest.mark.parametrize("log_exists", [False, True])
def test_api_that_cannot_open_gives_its_reason(project, log_exists):
    if log_exists:
        (project / "data").mkdir()
        (project / "data" / "api.log").write_text(
            json.dumps({"code": "old_failure", "message": "old", "hint": "old"}) + "\n",
            encoding="utf-8",
        )
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        holder.bind(("127.0.0.1", port_of(project)))
        expected = "api_port_in_use"
    else:
        holder = None
        (project / "blocked").write_text("file", encoding="utf-8")
        (project / "configs" / "device.json").write_text(
            json.dumps({"data_path": "blocked"}), encoding="utf-8"
        )
        expected = "data_path_unusable"

    async def use(session):
        with pytest.raises(ApiNotReady) as caught:
            await session.connect()
        return caught.value.code, caught.value.message

    try:
        code, message = asyncio.run(with_session(project, use))
    finally:
        if holder is not None:
            holder.close()
    assert code == expected
    assert message
