import ipaddress
import logging
from collections.abc import Collection

from fastapi import FastAPI, Request
from starlette.responses import Response

from strategy_lab.api.errors import error_response, internal_error
from strategy_lab.config.origins import is_valid_port, parse_origin
from strategy_lab.errors import SlabError

logger = logging.getLogger("strategy_lab.api")

CHANGING_METHODS = {"POST", "PATCH", "PUT", "DELETE"}
JSON_METHODS = {"POST", "PATCH"}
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


def _is_json(content_type: str | None) -> bool:
    if not content_type:
        return False
    return content_type.split(";", 1)[0].strip().lower() == "application/json"


def _origin_refused(message: str, hint: str) -> SlabError:
    return SlabError("origin_refused", message, hint)


def install_protection(app: FastAPI, allowed_origins: Collection[str] = ()) -> None:
    allowed = tuple(allowed_origins)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        origins = request.headers.getlist("origin")
        if len(origins) > 1:
            return _refuse(
                _origin_refused(
                    "Request has more than one Origin header.",
                    "Send at most one Origin header.",
                ),
                None,
            )
        origin = origins[0] if origins else None
        accepted_origin = None
        if origin is not None:
            if origin_allowed(origin, allowed):
                accepted_origin = origin
            else:
                return _refuse(
                    _origin_refused(
                        "Request origin is not allowed.",
                        "Open the page from localhost or an allowed origin, or add it to allowed_origins in configs/api.json.",
                    ),
                    None,
                )
        host = request.headers.get("host")
        if not host_allowed(host):
            return _refuse(
                _origin_refused(
                    "Request host is not allowed.",
                    "Use localhost or an IP address as the API address; site names are refused.",
                ),
                accepted_origin,
            )
        method = request.method.upper()
        if (
            method == "OPTIONS"
            and request.headers.get("access-control-request-method") is not None
        ):
            if accepted_origin is None:
                return _refuse(
                    _origin_refused(
                        "Preflight requires an allowed Origin header.",
                        "Open the page from localhost or an allowed origin.",
                    ),
                    None,
                )
            return _preflight(accepted_origin)
        if method in CHANGING_METHODS:
            if request.headers.get("x-slab-client") != "1":
                return _refuse(
                    _origin_refused(
                        "Requests that change data require X-Slab-Client: 1.",
                        "Send the X-Slab-Client: 1 header.",
                    ),
                    accepted_origin,
                )
            if method in JSON_METHODS and not _is_json(
                request.headers.get("content-type")
            ):
                return _refuse(
                    SlabError(
                        "usage_error",
                        "Content-Type must be application/json.",
                        "Send the request body as application/json.",
                    ),
                    accepted_origin,
                )
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled error while serving API request")
            response = error_response(internal_error())
        _add_cors(response, accepted_origin)
        return response
