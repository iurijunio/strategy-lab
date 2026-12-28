from fastapi import APIRouter, Request

from strategy_lab.api.models import WorkerState
from strategy_lab.api.worker_state import worker_state
from strategy_lab.jobs.manage.common import existing_data_path
from strategy_lab.storage.queue.run_requested import mark_queued_run_requested

router = APIRouter()


@router.get("/worker", response_model=WorkerState)
def get_worker(request: Request) -> dict:
    return worker_state(request.app.state.root, request.app.state.watcher)


@router.post("/worker", response_model=WorkerState)
def post_worker(request: Request) -> dict:
    data_path = existing_data_path(request.app.state.root)
    if data_path is not None:
        mark_queued_run_requested(data_path)
    return request.app.state.watcher.check_and_state(restart=True)
