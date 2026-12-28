from fastapi import APIRouter, Request

from strategy_lab import instruments as instrument_ops
from strategy_lab.api.models import (
    InstrumentCreateBody,
    InstrumentCreated,
    InstrumentDeleted,
    InstrumentsResponse,
)

router = APIRouter()


@router.get("/instruments", response_model=InstrumentsResponse)
def list_instruments(request: Request) -> InstrumentsResponse:
    return InstrumentsResponse(
        **instrument_ops.list_instruments(request.app.state.root)
    )


@router.post("/instruments", response_model=InstrumentCreated, status_code=201)
def create_instrument(
    request: Request, body: InstrumentCreateBody
) -> InstrumentCreated:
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
