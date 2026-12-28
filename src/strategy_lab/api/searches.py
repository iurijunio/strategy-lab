from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request

from strategy_lab import strategies as strategy_registry
from strategy_lab.api.models import (
    PlanResponse,
    SearchCreated,
    SearchRequest,
    StrategiesResponse,
)
from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.start import start_search
from strategy_lab.mining.planning.plan import plan_payload, search_plan

router = APIRouter()


@router.get(
    "/strategies",
    response_model=StrategiesResponse,
    response_model_exclude_none=True,
)
def list_strategies(request: Request) -> StrategiesResponse:
    return StrategiesResponse(strategies=_strategy_items(request.app.state.root))


def _strategy_items(root: Path) -> list[dict[str, Any]]:
    items = []
    for declaration in strategy_registry.list_declarations():
        item: dict[str, Any] = {
            "name": declaration.name,
            "label": declaration.label,
            "instruments": [],
            "parameters": [param.name for param in declaration.params],
            "parameter_labels": {
                param.name: param.label for param in declaration.params
            },
        }
        try:
            loaded = load_config(root, f"strategies/{declaration.name}")
        except SlabError as exc:
            item["error"] = exc.code
        else:
            item["instruments"] = sorted(loaded.model.instruments)
        items.append(item)
    return items


@router.post("/searches/plan", response_model=PlanResponse)
def plan_search(request: Request, payload: SearchRequest) -> dict[str, Any]:
    result = search_plan(
        request.app.state.root,
        payload.strategy,
        payload.instrument,
        payload.changes,
    )
    return plan_payload(result)


@router.post("/searches", response_model=SearchCreated)
def create_search(request: Request, payload: SearchRequest) -> dict[str, Any]:
    root = request.app.state.root
    started = start_search(
        root,
        payload.strategy,
        payload.instrument,
        changes=payload.changes,
        run_requested=payload.run,
    )
    watcher = request.app.state.watcher
    if payload.run:
        worker = watcher.check_and_state(restart=True)
    else:
        worker = watcher.state()
    return {
        "id": started["id"],
        "state": started["state"],
        "total_rounds": started["total_rounds"],
        "warnings": started["warnings"],
        "worker": worker,
    }
