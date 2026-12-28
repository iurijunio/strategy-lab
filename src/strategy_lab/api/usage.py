from fastapi import APIRouter, Request

from strategy_lab.api.models import UsageResponse

router = APIRouter()


@router.get("/usage", response_model=UsageResponse)
def usage(request: Request) -> UsageResponse:
    return UsageResponse(**request.app.state.usage_meter.read())
