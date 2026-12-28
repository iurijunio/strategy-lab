from fastapi import APIRouter, Request

from strategy_lab.api.models import DeviceResponse
from strategy_lab.device import device_summary

router = APIRouter()


@router.get("/device", response_model=DeviceResponse)
def device(request: Request) -> DeviceResponse:
    return DeviceResponse(**device_summary(request.app.state.root))
