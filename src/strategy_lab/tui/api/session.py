import asyncio
import time
from pathlib import Path
from typing import Any

from strategy_lab.tui.api.client import ApiClient, ApiOffline, ApiUnexpected
from strategy_lab.tui.api.process import ApiProcess, open_api

START_SECONDS = 60.0
RETRY_SECONDS = 0.1


class ApiNotReady(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ApiSession:
    def __init__(self, root: Path, client: ApiClient) -> None:
        self.client = client
        self._root = root
        self._process: ApiProcess | None = None

    @property
    def opened_here(self) -> bool:
        return self._process is not None and self._process.is_alive()

    async def connect(self) -> dict[str, Any]:
        try:
            return await self._health()
        except ApiOffline:
            pass
        if not self.opened_here:
            await self.close()
            try:
                self._process = open_api(self._root)
            except OSError as exc:
                raise ApiNotReady("api_start_failed", str(exc)) from exc
        return await self._wait_ready(self._process)

    async def close(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            await asyncio.to_thread(process.close)

    async def _wait_ready(self, process: ApiProcess) -> dict[str, Any]:
        deadline = time.monotonic() + START_SECONDS
        while True:
            alive = process.is_alive()
            try:
                return await self._health()
            except ApiOffline:
                if not alive:
                    failure = process.failure() or {}
                    await self.close()
                    raise ApiNotReady(
                        failure.get("code", "api_start_failed"),
                        failure.get("message", ""),
                    ) from None
                if time.monotonic() > deadline:
                    await self.close()
                    raise ApiNotReady("api_start_timeout", "") from None
            await asyncio.sleep(RETRY_SECONDS)

    async def _health(self) -> dict[str, Any]:
        try:
            return await self.client.health()
        except ApiUnexpected as exc:
            await self.close()
            raise ApiNotReady("api_port_in_use", str(exc)) from exc
