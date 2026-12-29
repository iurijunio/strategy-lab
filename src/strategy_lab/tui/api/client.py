from typing import Any

import httpx

API_PREFIX = "/api/v1"
CONNECT_SECONDS = 0.5
DEFAULT_TIMEOUT = httpx.Timeout(10.0, connect=CONNECT_SECONDS)
HEALTH_TIMEOUT = httpx.Timeout(2.0, connect=CONNECT_SECONDS)


class ApiOffline(Exception):
    pass


class ApiUnexpected(Exception):
    pass


class ApiRefusal(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        hint: str = "",
        field: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.field = field
        self.details = details or {}


class ApiClient:
    def __init__(
        self, base_url: str, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url,
            transport=transport,
            timeout=DEFAULT_TIMEOUT,
            trust_env=False,
        )

    async def health(self) -> dict[str, Any]:
        answer = await self._request("GET", "/health", timeout=HEALTH_TIMEOUT)
        if answer.get("status") != "ok" or "restart_required" not in answer:
            raise ApiUnexpected("health answer is not from this API")
        return answer

    async def get(self, path: str, **options: Any) -> dict[str, Any]:
        return await self._request("GET", path, **options)

    async def post(
        self, path: str, *, body: dict[str, Any] | None = None, **options: Any
    ) -> dict[str, Any]:
        return await self._request("POST", path, json=body or {}, **options)

    async def patch(
        self, path: str, *, body: dict[str, Any], **options: Any
    ) -> dict[str, Any]:
        return await self._request("PATCH", path, json=body, **options)

    async def delete(self, path: str, **options: Any) -> dict[str, Any]:
        return await self._request("DELETE", path, **options)

    async def close(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, **options: Any) -> dict[str, Any]:
        headers = {} if method == "GET" else {"X-Slab-Client": "1"}
        try:
            response = await self._http.request(
                method, API_PREFIX + path, headers=headers, **options
            )
        except (httpx.ProtocolError, httpx.DecodingError) as exc:
            raise ApiUnexpected(str(exc)) from exc
        except httpx.TransportError as exc:
            raise ApiOffline(str(exc)) from exc
        return _read_answer(response)


def _read_answer(response: httpx.Response) -> dict[str, Any]:
    try:
        answer = response.json()
    except ValueError as exc:
        raise ApiUnexpected("answer is not JSON") from exc
    if not isinstance(answer, dict):
        raise ApiUnexpected("answer is not a JSON object")
    if response.is_success:
        return answer
    code, message = answer.get("code"), answer.get("message")
    if not isinstance(code, str) or not isinstance(message, str):
        raise ApiUnexpected(f"unknown answer with status {response.status_code}")
    details = {
        key: value
        for key, value in answer.items()
        if key not in {"code", "message", "hint", "field", "file", "line"}
    }
    raise ApiRefusal(
        code, message, answer.get("hint") or "", answer.get("field"), details
    )
