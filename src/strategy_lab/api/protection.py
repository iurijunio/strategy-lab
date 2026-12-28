import ipaddress
from collections.abc import Collection

from fastapi import FastAPI
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect
from starlette.responses import Response

from strategy_lab.api.errors import error_response, internal_error, log_unhandled_error
from strategy_lab.config.origins import is_valid_port, parse_origin
from strategy_lab.errors import SlabError

CHANGING_METHODS = {"POST", "PATCH", "PUT", "DELETE"}
JSON_METHODS = {"POST", "PATCH"}
UPLOAD_MEDIA_TYPE = "application/vnd.apache.parquet"
ALLOWED_METHODS = "GET, POST, PATCH, DELETE"
ALLOWED_HEADERS = "Content-Type, X-Slab-Client"


def host_allowed(header: str | None) -> bool:
    if not header:
        return False
    if header.startswith("["):
        end = header.find("]")
        if end == -1:
            return False
        try:
            ipaddress.IPv6Address(header[1:end])
        except ValueError:
            return False
        tail = header[end + 1 :]
        if not tail:
            return True
        return tail.startswith(":") and is_valid_port(tail[1:])
    if ":" in header:
        host, _, port = header.partition(":")
        if ":" in port or not is_valid_port(port):
            return False
    else:
        host = header
    if host.lower() == "localhost":
        return True
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        return False
    return True


def origin_allowed(origin: str, allowed_origins: Collection[str] | None = None) -> bool:
    parsed = parse_origin(origin)
    if parsed is None:
        return False
    scheme, host, _ = parsed
    if scheme == "http" and host in {"localhost", "127.0.0.1"}:
        return True
    if not allowed_origins:
        return False
    return parsed in {parse_origin(item) for item in allowed_origins} - {None}


def cors_headers(origin: str) -> dict[str, str]:
    return {
        "Access-Control-Allow-Origin": origin,
        "Vary": "Origin",
    }


def _add_cors(response: Response, origin: str | None) -> None:
    if origin is None:
        return
    for name, value in cors_headers(origin).items():
        response.headers[name] = value


def _add_cors_message(message: dict, origin: str | None) -> None:
    if origin is None:
        return
    headers = [
        (name, value)
        for name, value in message.get("headers", [])
        if name.lower() not in {b"access-control-allow-origin", b"vary"}
    ]
    headers.append((b"access-control-allow-origin", origin.encode("latin-1")))
    headers.append((b"vary", b"Origin"))
    message["headers"] = headers


def _refuse(error: SlabError, accepted_origin: str | None) -> Response:
    response = error_response(error)
    _add_cors(response, accepted_origin)
    return response


def _preflight(origin: str) -> Response:
    headers = {
        **cors_headers(origin),
        "Access-Control-Allow-Methods": ALLOWED_METHODS,
        "Access-Control-Allow-Headers": ALLOWED_HEADERS,
    }
    return Response(status_code=200, headers=headers)


def _media_type(content_type: str | None) -> str:
    if not content_type:
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def _is_json(content_type: str | None) -> bool:
    return _media_type(content_type) == "application/json"


def _is_upload_route(method: str, path: str) -> bool:
    if method != "POST":
        return False
    parts = path.split("/")
    return (
        len(parts) == 6
        and parts[0] == ""
        and parts[1] == "api"
        and parts[2] == "v1"
        and parts[3] == "instruments"
        and parts[4] != ""
        and parts[5] == "files"
    )


def _origin_refused(message: str, hint: str) -> SlabError:
    return SlabError("origin_refused", message, hint)


class ProtectionMiddleware:
    def __init__(self, app, allowed_origins: Collection[str] = ()):
        self.app = app
        self.allowed_origins = tuple(allowed_origins)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        accepted_origin = None
        response_started = False

        async def send_with_cors(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                _add_cors_message(message, accepted_origin)
            await send(message)

        try:
            headers = Headers(scope=scope)
            origins = headers.getlist("origin")
            if len(origins) > 1:
                response = _refuse(
                    _origin_refused(
                        "Request has more than one Origin header.",
                        "Send at most one Origin header.",
                    ),
                    None,
                )
                await response(scope, receive, send)
                return
            origin = origins[0] if origins else None
            if origin is not None:
                if origin_allowed(origin, self.allowed_origins):
                    accepted_origin = origin
                else:
                    response = _refuse(
                        _origin_refused(
                            "Request origin is not allowed.",
                            "Open the page from localhost or an allowed origin, or add it to allowed_origins in configs/api.json.",
                        ),
                        None,
                    )
                    await response(scope, receive, send)
                    return
            host = headers.get("host")
            if not host_allowed(host):
                response = _refuse(
                    _origin_refused(
                        "Request host is not allowed.",
                        "Use localhost or an IP address as the API address; site names are refused.",
                    ),
                    accepted_origin,
                )
                await response(scope, receive, send)
                return
            method = scope["method"].upper()
            if (
                method == "OPTIONS"
                and headers.get("access-control-request-method") is not None
            ):
                if accepted_origin is None:
                    response = _refuse(
                        _origin_refused(
                            "Preflight requires an allowed Origin header.",
                            "Open the page from localhost or an allowed origin.",
                        ),
                        None,
                    )
                else:
                    response = _preflight(accepted_origin)
                await response(scope, receive, send)
                return
            if method in CHANGING_METHODS:
                if headers.get("x-slab-client") != "1":
                    response = _refuse(
                        _origin_refused(
                            "Requests that change data require X-Slab-Client: 1.",
                            "Send the X-Slab-Client: 1 header.",
                        ),
                        accepted_origin,
                    )
                    await response(scope, receive, send)
                    return
                if method in JSON_METHODS:
                    upload = _is_upload_route(method, scope["path"])
                    expected = UPLOAD_MEDIA_TYPE if upload else "application/json"
                    if _media_type(headers.get("content-type")) != expected:
                        response = _refuse(
                            SlabError(
                                "usage_error",
                                f"Content-Type must be {expected}.",
                                f"Send the request body as {expected}.",
                            ),
                            accepted_origin,
                        )
                        await response(scope, receive, send)
                        return
            await self.app(scope, receive, send_with_cors)
        except ClientDisconnect:
            return
        except Exception as exc:
            log_unhandled_error(exc)
            if response_started:
                try:
                    await send(
                        {
                            "type": "http.response.body",
                            "body": b"",
                            "more_body": False,
                        }
                    )
                except Exception:
                    pass
                return
            response = error_response(internal_error())
            _add_cors(response, accepted_origin)
            try:
                await response(scope, receive, send)
            except Exception:
                pass


def install_protection(app: FastAPI, allowed_origins: Collection[str] = ()) -> None:
    app.add_middleware(ProtectionMiddleware, allowed_origins=tuple(allowed_origins))
