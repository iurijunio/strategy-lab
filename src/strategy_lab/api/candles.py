from typing import Any

from fastapi import APIRouter, Body, Request

from strategy_lab.api.candle_models import (
    CandleDeleted,
    CandleImportBody,
    CandlesResponse,
    OperationItem,
)
from strategy_lab.config.instruments import (
    instrument_file_exists,
    instrument_not_found,
    is_valid_instrument_name,
)

router = APIRouter()


def _require_instrument(root: Any, name: str) -> None:
    config_name = f"instruments/{name}"
    if not isinstance(name, str) or not is_valid_instrument_name(name):
        raise instrument_not_found(config_name)
    if not instrument_file_exists(root, config_name):
        raise instrument_not_found(config_name)


@router.get("/candles", response_model=CandlesResponse)
def list_candles_route(request: Request) -> CandlesResponse:
    from strategy_lab import candles as candle_ops

    payload = candle_ops.list_candles(request.app.state.root)
    items = []
    for item in payload["instruments"]:
        error = item["error"]
        items.append(
            {
                **item,
                "error": None if error is None else error.to_dict(),
            }
        )
    return CandlesResponse(instruments=items)


@router.post(
    "/candles/{instrument}/import",
    response_model=OperationItem,
    status_code=202,
)
def import_candles_route(
    request: Request,
    instrument: str,
    body: CandleImportBody | None = Body(default=None),
) -> dict[str, Any]:
    from strategy_lab import candles as candle_ops

    root = request.app.state.root
    _require_instrument(root, instrument)
    read_all = bool(body is not None and body.read_all)
    return request.app.state.operations.start(
        "import",
        instrument,
        lambda: candle_ops.format_import_result(
            candle_ops.import_candles_for(root, instrument, read_all=read_all)
        ),
    )


@router.post(
    "/candles/{instrument}/verify",
    response_model=OperationItem,
    status_code=202,
)
def verify_candles_route(request: Request, instrument: str) -> dict[str, Any]:
    from strategy_lab import candles as candle_ops

    root = request.app.state.root
    _require_instrument(root, instrument)
    return request.app.state.operations.start(
        "verify",
        instrument,
        lambda: candle_ops.format_verify_result(
            candle_ops.verify_candles_for(root, instrument)
        ),
    )


@router.delete("/candles/{instrument}", response_model=CandleDeleted)
def delete_candles_route(request: Request, instrument: str) -> CandleDeleted:
    from strategy_lab import candles as candle_ops

    root = request.app.state.root
    if not is_valid_instrument_name(instrument):
        raise instrument_not_found(f"instruments/{instrument}")
    request.app.state.operations.raise_if_busy(instrument)
    result = candle_ops.delete_candles_for(root, instrument)
    return CandleDeleted(**candle_ops.format_delete_result(result))


@router.get("/operations/{operation_id}", response_model=OperationItem)
def operation_route(request: Request, operation_id: str) -> dict[str, Any]:
    return request.app.state.operations.get(operation_id)
