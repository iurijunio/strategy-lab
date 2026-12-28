from typing import Any

from fastapi import APIRouter, Request

from strategy_lab import instruments as instrument_ops
from strategy_lab.api.models import (
    InstrumentCreateBody,
    InstrumentCreated,
    InstrumentDeleted,
    InstrumentsResponse,
)
from strategy_lab.api.params import valid_text

router = APIRouter()


def _check_text(value: Any, path: str) -> None:
    if isinstance(value, str):
        valid_text(value, path)
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                valid_text(key, path)
            _check_text(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _check_text(item, f"{path}.{index}")


@router.get("/instruments", response_model=InstrumentsResponse)
def list_instruments(request: Request) -> InstrumentsResponse:
    return InstrumentsResponse(
        **instrument_ops.list_instruments(request.app.state.root)
    )


@router.post("/instruments", response_model=InstrumentCreated, status_code=201)
def create_instrument(
    request: Request, body: InstrumentCreateBody
) -> InstrumentCreated:
    valid_text(body.instrument, "instrument")
    valid_text(body.ranges_from, "ranges_from")
    _check_text(body.sheet, "sheet")
    payload = instrument_ops.create_instrument(
        request.app.state.root,
        body.instrument,
        body.sheet,
        body.ranges_from,
    )
    return InstrumentCreated(**payload)


@router.delete("/instruments/{name}", response_model=InstrumentDeleted)
def delete_instrument(request: Request, name: str) -> InstrumentDeleted:
    payload = instrument_ops.delete_instrument(request.app.state.root, name)
    return InstrumentDeleted(**payload)
