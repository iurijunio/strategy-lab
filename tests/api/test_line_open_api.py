import pytest

from api_results_support import (
    assert_error,
    assert_opened_response,
    client_for_project,
    run_cli,
)
from job_support import make_project, make_task
from line_support import Quiet

from strategy_lab.errors import SlabError
from strategy_lab.jobs.prepare.signature import code_signature
from strategy_lab.jobs.worker.loop import run_worker


def _line_search_project(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    answer = run_worker(project.root, stream=Quiet(), signature=code_signature())
    assert answer["tasks"][0]["state"] == "done"
    return project, task


def test_opened_line_fields_types_and_cli_values(tmp_path, capsys):
    project, task = _line_search_project(tmp_path)
    line_id = "1-0"
    url = f"/api/v1/searches/{task.id}/lines/{line_id}"
    with client_for_project(project.root) as client:
        response = client.get(url)
    assert response.status_code == 200
    payload = response.json()
    assert_opened_response(payload)
    assert payload["line"]["id"] == line_id
    assert payload["line"]["round"] == 1
    if payload["line"]["stop_type"] == "points":
        assert type(payload["line"]["stop"]) is int
    else:
        assert type(payload["line"]["stop"]) is float
    assert type(payload["line"]["target"]) is float
    assert payload["trades"]
    assert len(payload["equity"]) == len(payload["trades"])
    cli_payload = run_cli(
        capsys,
        ["search", "line", str(task.id), line_id],
        project.root,
    )
    assert payload == cli_payload


def test_opened_line_task_and_round_errors(api_multi):
    with client_for_project(api_multi.root) as client:
        missing = client.get("/api/v1/searches/999/lines/1-0")
        assert_error(missing, 404, "task_not_found")
        pending = client.get(f"/api/v1/searches/{api_multi.task_id}/lines/99-0")
        payload = assert_error(pending, 409, "round_not_finished")
        assert payload["round"] == 99


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("wait_timeout", 500),
        ("query_memory_limit", 500),
        ("round_format_unsupported", 500),
        ("round_file_corrupted", 500),
        ("round_file_not_found", 404),
        ("line_not_found", 404),
        ("task_not_found", 404),
        ("round_not_finished", 409),
        ("task_state_invalid", 409),
        ("strategy_invalid", 400),
        ("candles_not_found", 404),
        ("holdout_unavailable", 500),
        ("schema_invalid", 500),
    ],
)
def test_opened_line_error_status_mapping(client, monkeypatch, code, status):
    import strategy_lab.api.results as results_api

    def failing(*args, **kwargs):
        raise SlabError(code, "Problem.", "Fix it.")

    monkeypatch.setattr(results_api, "open_line", failing)
    response = client.get("/api/v1/searches/1/lines/1-0")
    payload = assert_error(response, status, code)
    assert set(payload) == {"code", "message", "hint"}


@pytest.mark.parametrize(
    ("code", "status", "cli_hint", "api_hint"),
    [
        (
            "line_not_found",
            404,
            "Use a line id from 'slab search results'.",
            "List the lines of the task and use one of their ids.",
        ),
        (
            "wait_timeout",
            500,
            "Try again, close other heavy programs, or run 'slab search line' "
            "from a terminal.",
            "Try again or close other heavy programs.",
        ),
        (
            "task_state_invalid",
            409,
            "Start a new task or run the existing one with 'slab worker'.",
            "Start a new search or run the existing one in the worker.",
        ),
        (
            "query_memory_limit",
            500,
            "Close other programs using memory, narrow the query with --round "
            "or --sweep, or free space in the system temp folder.",
            "Close other programs using memory, narrow the query or free space "
            "in the system temp folder.",
        ),
    ],
)
def test_opened_line_replaces_cli_hints(
    client, monkeypatch, code, status, cli_hint, api_hint
):
    import strategy_lab.api.results as results_api

    def failing(*args, **kwargs):
        raise SlabError(code, "Problem.", cli_hint)

    monkeypatch.setattr(results_api, "open_line", failing)
    response = client.get("/api/v1/searches/1/lines/1-0")
    payload = assert_error(response, status, code)
    assert payload["message"] == "Problem."
    assert payload["hint"] == api_hint


def test_opened_line_passes_a_valid_constant_timeout(client, monkeypatch):
    import strategy_lab.api.results as results_api

    seen = {}

    def capture(root, task_id, line_id, *, timeout):
        seen["timeout"] = timeout
        raise SlabError("line_not_found", "Missing.", "Use another line id.")

    monkeypatch.setattr(results_api, "open_line", capture)
    response = client.get("/api/v1/searches/1/lines/1-0")
    assert_error(response, 404, "line_not_found")
    assert type(seen["timeout"]) in (int, float)
    assert seen["timeout"] > 0
