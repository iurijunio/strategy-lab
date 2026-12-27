import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from strategy_lab.errors import SlabError

logger = logging.getLogger("strategy_lab.api")

ERROR_STATUS: dict[str, int] = {
    "usage_error": 400,
    "config_unknown_field": 400,
    "config_invalid_value": 400,
    "config_invalid_json": 400,
    "config_duplicate_field": 400,
    "strategy_invalid": 400,
    "origin_refused": 403,
    "route_not_found": 404,
    "task_not_found": 404,
    "line_not_found": 404,
    "family_not_found": 404,
    "operation_not_found": 404,
    "config_not_found": 404,
    "instrument_not_found": 404,
    "strategy_not_found": 404,
    "candles_not_found": 404,
    "round_file_not_found": 404,
    "method_not_allowed": 405,
    "task_state_invalid": 409,
    "round_not_finished": 409,
    "code_changed": 409,
    "candles_in_use": 409,
    "instrument_in_use": 409,
    "confirmation_required": 409,
    "export_file_exists": 409,
    "device_config_busy": 409,
    "worker_running": 409,
    "internal_error": 500,
    "worker_start_failed": 500,
    "round_file_corrupted": 500,
    "api_port_in_use": 500,
}


def status_for(code: str) -> int:
    return ERROR_STATUS.get(code, 500)


def error_response(error: SlabError) -> JSONResponse:
    return JSONResponse(status_code=status_for(error.code), content=error.to_dict())


def internal_error() -> SlabError:
    return SlabError(
        "internal_error",
        "Unexpected internal error.",
        "Report this problem with what you were doing.",
    )


def _validation_error(exc: RequestValidationError) -> SlabError:
    errors = exc.errors()
    first = errors[0] if errors else {}
    loc = first.get("loc", ())
    parts = [
        str(part)
        for part in loc
        if not isinstance(part, int)
        and str(part) not in {"body", "query", "path", "header", "cookie"}
    ]
    field = ".".join(parts) or None
    reason = first.get("msg", "Invalid request.")
    return SlabError(
        "usage_error",
        f"Invalid request: {reason}.",
        "Check the request parameters and body.",
        field=field,
    )


def _http_error(request: Request, exc: StarletteHTTPException) -> SlabError:
    if exc.status_code == 404:
        return SlabError(
            "route_not_found",
            f"Route '{request.url.path}' was not found.",
            "Check the API path under /api/v1.",
        )
    if exc.status_code == 405:
        return SlabError(
            "method_not_allowed",
            f"Method '{request.method}' is not allowed for '{request.url.path}'.",
            "Use one of the allowed HTTP methods for this route.",
        )
    if exc.status_code == 400:
        return SlabError(
            "usage_error",
            "Invalid request.",
            "Check the request parameters and body.",
        )
    return internal_error()


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(SlabError)
    async def slab_error_handler(request: Request, exc: SlabError):
        return error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return error_response(_validation_error(exc))

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        return error_response(_http_error(request, exc))

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception):
        logger.exception("Unhandled error while serving API request")
        return error_response(internal_error())
