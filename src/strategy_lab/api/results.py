from fastapi import APIRouter, Request

from strategy_lab.api.params import parse_task_id
from strategy_lab.api.results_models import LinesResponse, OpenedLine
from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.line_process import DEFAULT_TIMEOUT_SECONDS, open_line
from strategy_lab.mining.files.line_ids import parse_line_id

router = APIRouter()
LINE_NOT_FOUND_HINT = "List the lines of the task and use one of their ids."
QUERY_MEMORY_HINT = (
    "Close other programs using memory, narrow the query or free space "
    "in the system temp folder."
)
_LINES_HINTS = {
    "round_not_finished": "Wait for the round to finish or omit the round filter.",
    "query_memory_limit": QUERY_MEMORY_HINT,
}
_OPENED_HINTS = {
    "line_not_found": LINE_NOT_FOUND_HINT,
    "wait_timeout": "Try again or close other heavy programs.",
    "task_state_invalid": "Start a new search or run the existing one in the worker.",
    "query_memory_limit": QUERY_MEMORY_HINT,
}


def _line_not_found(line_id, task_id):
    return SlabError(
        "line_not_found",
        f"Line '{line_id}' was not found in task {task_id}.",
        LINE_NOT_FOUND_HINT,
    )


def _with_hint(error, hints):
    hint = hints.get(error.code)
    if hint is None or hint == error.hint:
        return error
    return SlabError(
        error.code,
        error.message,
        hint,
        file=error.file,
        field=error.field,
        line=error.line,
        details=error.details,
    )


@router.get("/searches/{task_id}/lines", response_model=LinesResponse)
def lines_route(request: Request, task_id: str) -> dict:
    task_number = parse_task_id(task_id)
    from strategy_lab.jobs.manage.results import search_lines

    try:
        return search_lines(
            request.app.state.root,
            task_number,
            params=request.query_params.multi_items(),
        )
    except SlabError as exc:
        raise _with_hint(exc, _LINES_HINTS) from None


@router.get("/searches/{task_id}/lines/{line_id}", response_model=OpenedLine)
def line_route(request: Request, task_id: str, line_id: str) -> dict:
    task_number = parse_task_id(task_id)
    if parse_line_id(line_id) is None:
        raise _line_not_found(line_id, task_number)
    try:
        return open_line(
            request.app.state.root,
            task_number,
            line_id,
            timeout=DEFAULT_TIMEOUT_SECONDS,
        )
    except SlabError as exc:
        raise _with_hint(exc, _OPENED_HINTS) from None
