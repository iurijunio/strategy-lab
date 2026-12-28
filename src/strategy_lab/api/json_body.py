import json
from typing import Any

from fastapi import FastAPI
from starlette.datastructures import Headers

from strategy_lab.api.errors import error_response
from strategy_lab.config.read import DuplicateField, InvalidConstant, strict_json_loads
from strategy_lab.errors import SlabError

MAX_BODY_DEPTH = 64


def parse_json_body(raw: bytes) -> Any:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _invalid("Request body is not valid UTF-8.") from None
    if text.startswith("\ufeff"):
        raise _invalid("Request body must not start with a UTF-8 BOM.")
    _check_depth(text)
    try:
        value = strict_json_loads(text)
    except DuplicateField as duplicate:
        field = _safe_field(duplicate.field)
        raise _invalid(
            f"Field '{field}' appears more than once in the request body.",
            field,
        ) from None
    except InvalidConstant as invalid:
        raise _invalid(
            f"Invalid JSON constant '{invalid.token}' in the request body."
        ) from None
    except json.JSONDecodeError as exc:
        raise _invalid(
            f"Malformed JSON in the request body at line {exc.lineno}, "
            f"column {exc.colno}: {exc.msg}."
        ) from None
    except RecursionError:
        raise _invalid("JSON in the request body is nested too deeply.") from None
    except ValueError as exc:
        raise _invalid(
            f"JSON in the request body contains an invalid value: {exc}."
        ) from None
    _check_text(value)
    return value


class JSONBodyMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        content_type = Headers(scope=scope).get("content-type")
        if not _is_json(content_type):
            await self.app(scope, receive, send)
            return
        chunks = []
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
        raw = b"".join(chunks)
        if raw:
            try:
                parse_json_body(raw)
            except SlabError as error:
                response = error_response(error)
                await response(scope, receive, send)
                return
        body_sent = False

        async def replay_receive():
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": raw, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


def install_json_body(app: FastAPI) -> None:
    app.add_middleware(JSONBodyMiddleware)


def _check_depth(text: str) -> None:
    depth = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > MAX_BODY_DEPTH:
                raise _invalid("JSON in the request body is nested too deeply.")
        elif char in "]}":
            depth -= 1


def _check_text(value: Any, path: str = "") -> None:
    if isinstance(value, str):
        _require_unicode(value, path)
        return
    if isinstance(value, dict):
        items = value.items()
    elif isinstance(value, list):
        items = enumerate(value)
    else:
        return
    for key, item in items:
        name = _safe_field(str(key))
        item_path = f"{path}.{name}" if path else name
        _require_unicode(str(key), item_path)
        _check_text(item, item_path)


def _require_unicode(text: str, path: str) -> None:
    if _safe_field(text) != text:
        raise _invalid(
            f"Field '{path}' contains text that is not valid Unicode.",
            path or None,
        )


def _safe_field(text: str) -> str:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return text.encode("utf-8", "backslashreplace").decode("utf-8")
    return text


def _invalid(message: str, field: str | None = None) -> SlabError:
    return SlabError(
        "usage_error",
        message,
        "Send a valid JSON body with unique keys, standard values and depth up to 64.",
        field=field,
    )


def _is_json(content_type: str | None) -> bool:
    if not content_type:
        return False
    media_type = content_type.split(";", 1)[0].strip().lower()
    return media_type == "application/json" or media_type.endswith("+json")
