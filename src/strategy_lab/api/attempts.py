from fastapi import APIRouter, Request

from strategy_lab.api.attempts_models import (
    AttemptDeleteRequest,
    AttemptsDeleted,
    AttemptsResponse,
)
from strategy_lab.api.params import parse_query_int, usage_error, valid_text
from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.attempts import (
    delete_attempts_command,
    list_attempts_command,
)

ATTEMPT_QUERY_PARAMETERS = frozenset({"strategy", "instrument", "page", "page_size"})
MAX_PAGE_SIZE = 200
CONFIRMATION_HINT = "Send the same request with confirm set to true."
NO_SELECTION_HINT = "Send id, strategy or instrument to select the attempts to delete."

router = APIRouter()


def _parse_query(items):
    values = {}
    for name, value in items:
        if name not in ATTEMPT_QUERY_PARAMETERS:
            raise usage_error(name, f"Unknown query parameter '{name}'.")
        if name in values:
            raise usage_error(name, f"Query parameter '{name}' must appear once.")
        if not isinstance(value, str):
            raise usage_error(name, f"Query parameter '{name}' must be text.")
        values[name] = valid_text(value, name)
    page = parse_query_int(values.get("page", "1"), "page")
    if page < 1:
        raise usage_error("page", "Parameter 'page' must be one or more.")
    page_size = parse_query_int(values.get("page_size", "20"), "page_size")
    if page_size < 1:
        raise usage_error("page_size", "Parameter 'page_size' must be one or more.")
    if page_size > MAX_PAGE_SIZE:
        raise usage_error(
            "page_size",
            f"Parameter 'page_size' must be at most {MAX_PAGE_SIZE}.",
        )
    return values.get("strategy"), values.get("instrument"), page, page_size


def _selector(value, name):
    if value is None:
        return None
    value = valid_text(value, name)
    if not value.strip():
        raise usage_error(name, f"Field '{name}' must not be empty.")
    return value


@router.get("/attempts", response_model=AttemptsResponse)
def attempts_route(request: Request) -> dict:
    strategy, instrument, page, page_size = _parse_query(
        request.query_params.multi_items()
    )
    return list_attempts_command(
        request.app.state.root,
        strategy=strategy,
        instrument=instrument,
        page=page,
        page_size=page_size,
    )


@router.post("/attempts/delete", response_model=AttemptsDeleted)
def delete_attempts_route(request: Request, body: AttemptDeleteRequest) -> dict:
    strategy = _selector(body.strategy, "strategy")
    instrument = _selector(body.instrument, "instrument")
    if body.id is None and strategy is None and instrument is None:
        raise SlabError(
            "usage_error",
            "An attempt selection is required; refusing to delete every attempt.",
            NO_SELECTION_HINT,
        )
    try:
        result = delete_attempts_command(
            request.app.state.root,
            attempt_id=body.id,
            strategy=strategy,
            instrument=instrument,
            yes=body.confirm,
        )
    except SlabError as exc:
        if exc.code != "confirmation_required":
            raise
        raise SlabError(
            exc.code,
            exc.message,
            CONFIRMATION_HINT,
            file=exc.file,
            field=exc.field,
            line=exc.line,
            details=exc.details,
        ) from None
    return {"deleted": result["deleted"], "effect": result["effect"]}
