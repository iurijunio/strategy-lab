from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CandleImportBody(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    read_all: bool = Field(default=False, alias="all")


class CandleInstrumentItem(BaseModel):
    instrument: str
    count: int
    first_candle: str | None
    last_candle: str | None
    holdout_months: int | None
    cut: str | None
    error: dict[str, Any] | None


class CandlesResponse(BaseModel):
    instruments: list[CandleInstrumentItem]


class CandleDeleted(BaseModel):
    instrument: str
    deleted_candles: int
    deleted_months: int


class OperationItem(BaseModel):
    id: str
    type: Literal["import", "verify"]
    instrument: str
    state: Literal["running", "done", "failed"]
    result: dict[str, Any] | None
    error: dict[str, Any] | None
