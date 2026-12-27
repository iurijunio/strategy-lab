from fastapi import APIRouter, Request

from strategy_lab.api.queue_models import (
    JobAction,
    JobDeleted,
    JobDetail,
    JobResume,
    JobsResponse,
)
from strategy_lab.jobs.manage.control import (
    cancel_job,
    pause_job,
    resume_job,
)
from strategy_lab.jobs.manage.remove import delete_job
from strategy_lab.jobs.manage.view import list_jobs, show_job

router = APIRouter()


def _action_payload(result: dict) -> dict:
    return {
        "id": result["id"],
        "state": result["state"],
        "pending": result["pending"],
        "pending_request": result["pending_request"],
    }


@router.get("/jobs", response_model=JobsResponse)
def get_jobs(request: Request) -> dict:
    return list_jobs(request.app.state.root, for_api=True)


@router.get("/jobs/{task_id}", response_model=JobDetail)
def get_job(request: Request, task_id: int) -> dict:
    return show_job(request.app.state.root, task_id, for_api=True)


@router.post("/jobs/{task_id}/pause", response_model=JobAction)
def pause_task(request: Request, task_id: int) -> dict:
    return _action_payload(pause_job(request.app.state.root, task_id))


@router.post("/jobs/{task_id}/resume", response_model=JobResume)
def resume_task(request: Request, task_id: int) -> dict:
    watcher = request.app.state.watcher
    watcher.check()
    result = resume_job(request.app.state.root, task_id, run_requested=True)
    worker = watcher.check_and_state(restart=True)
    return {**_action_payload(result), "worker": worker}


@router.post("/jobs/{task_id}/cancel", response_model=JobAction)
def cancel_task(request: Request, task_id: int) -> dict:
    return _action_payload(cancel_job(request.app.state.root, task_id))


@router.delete("/jobs/{task_id}", response_model=JobDeleted)
def remove_task(request: Request, task_id: int) -> dict:
    result = delete_job(request.app.state.root, task_id)
    return {
        "id": result["id"],
        "deleted": result["deleted"],
        "folder_removed": result["folder_removed"],
        "attempts_kept": result["attempts_kept"],
    }
