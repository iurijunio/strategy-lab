import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from strategy_lab.config.paths import project_root
from strategy_lab.errors import SlabError

logger = logging.getLogger("strategy_lab.api")
_ERROR_LOG_PREFIX = "Unhandled error while serving API request"
_ERROR_MESSAGE_LIMIT = 200
_ERROR_TYPE_LIMIT = 48
_ERROR_LOCATION_LIMIT = 96
_UNPRINTABLE = "<unprintable>"
_PROJECT_ROOT = project_root()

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
    "file_not_found": 404,
    "source_not_found": 404,
    "round_file_not_found": 404,
    "family_file_not_found": 404,
    "method_not_allowed": 405,
    "file_too_large": 413,
    "source_invalid": 422,
    "task_state_invalid": 409,
    "round_not_finished": 409,
    "code_changed": 409,
    "candles_in_use": 409,
    "file_exists": 409,
    "import_running": 409,
    "source_busy": 409,
    "source_missing_candles": 409,
    "device_clock_behind": 409,
    "instrument_exists": 409,
    "instrument_is_factory": 409,
    "instrument_in_use": 409,
    "confirmation_required": 409,
    "export_file_exists": 409,
    "device_config_busy": 409,
    "worker_running": 409,
    "internal_error": 500,
    "worker_start_failed": 500,
    "round_file_corrupted": 500,
    "api_port_in_use": 500,
    "query_memory_limit": 500,
    "wait_timeout": 500,
    "round_format_unsupported": 500,
    "family_file_corrupted": 500,
    "family_format_unsupported": 500,
    "schema_invalid": 500,
    "schema_unsupported": 500,
    "wal_unavailable": 500,
    "sqlite_unsupported": 500,
    "data_path_unusable": 500,
    "candles_corrupted": 500,
    "holdout_unavailable": 500,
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
        log_unhandled_error(exc)
        return error_response(internal_error())


def log_unhandled_error(exc: BaseException) -> None:
    try:
        line = _unhandled_error_line(exc)
    except Exception:
        line = f"{_ERROR_LOG_PREFIX}: {_UNPRINTABLE}"
    try:
        logger.error(line)
    except Exception:
        pass


def _unhandled_error_line(exc: BaseException) -> str:
    error_type = _limited_text(type(exc).__name__, _ERROR_TYPE_LIMIT)
    message = _limited_text(_read_message(exc), _ERROR_MESSAGE_LIMIT)
    line = f"{_ERROR_LOG_PREFIX}: {error_type}: {message}"
    location = _last_frame_location(exc)
    if location is not None:
        shortened = _limited_text(location, _ERROR_LOCATION_LIMIT, keep_end=True)
        line += f" at {shortened}"
    return line


def _read_message(exc: BaseException) -> str:
    try:
        text = str(exc)
    except Exception:
        return _UNPRINTABLE
    if not isinstance(text, str):
        return _UNPRINTABLE
    return text


def _limited_text(text: str, limit: int, *, keep_end: bool = False) -> str:
    chars = reversed(text) if keep_end else text
    pieces = []
    length = 0
    for char in chars:
        token = _escape_char(char)
        if length + len(token) > limit:
            break
        pieces.append(token)
        length += len(token)
    if keep_end:
        pieces.reverse()
    return "".join(pieces)


def _escape_char(char: str) -> str:
    if char == "\n":
        return "\\n"
    if char == "\r":
        return "\\r"
    if char == "\t":
        return "\\t"
    code = ord(char)
    if code < 32 or 127 <= code < 160:
        return f"\\x{code:02x}"
    if code in (0x2028, 0x2029) or 0xD800 <= code <= 0xDFFF:
        return f"\\u{code:04x}"
    return char


def _last_frame_location(exc: BaseException) -> str | None:
    frames = []
    traceback = exc.__traceback__
    while traceback is not None:
        filename = traceback.tb_frame.f_code.co_filename
        frames.append((filename, traceback.tb_lineno))
        traceback = traceback.tb_next
    if not frames:
        return None
    for filename, lineno in reversed(frames):
        relative = _project_relative_path(filename)
        if relative is not None:
            return f"{relative}:{lineno}"
    filename, lineno = frames[-1]
    return f"{Path(filename).name}:{lineno}"


def _project_relative_path(filename: str) -> str | None:
    if not filename:
        return None
    try:
        path = Path(filename).resolve()
        relative = path.relative_to(_PROJECT_ROOT)
    except (OSError, ValueError):
        return None
    if not path.is_file():
        return None
    if any(part.startswith(".") or part == "site-packages" for part in relative.parts):
        return None
    return relative.as_posix()
