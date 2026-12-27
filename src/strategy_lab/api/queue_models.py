from typing import Any

from pydantic import BaseModel

from strategy_lab.api.models import WorkerState


class JobRound(BaseModel):
    round_number: int
    round_key: str
    state: str
    started_at: str | None
    finished_at: str | None
    tests: int | None
    find_count: int | None
    end_reason: str | None
    elapsed_seconds: float | None
    summary: dict[str, Any] | None


class JobFamily(BaseModel):
    timeframe: str
    state: str
    count: int | None
    min_equal_trades: float | None
    failure_code: str | None
    failure_message: str | None


class JobItem(BaseModel):
    id: int
    type: str
    strategy: str
    instrument: str
    timeframes: list[str] | None
    state: str
    pending_request: str | None
    run_requested: bool
    created_at: str
    started_at: str | None
    finished_at: str | None
    failure_code: str | None
    failure_message: str | None
    total_rounds: int | None
    rounds_done: int
    current_round: int | None
    current_tests: int | None
    max_tests_per_round: int | None
    find_count: int | None
    elapsed_seconds: float


class JobsResponse(BaseModel):
    tasks: list[JobItem]


class JobDetail(JobItem):
    request: dict[str, Any] | None
    rounds: list[JobRound]
    families: list[JobFamily]


class JobAction(BaseModel):
    id: int
    state: str
    pending: bool
    pending_request: str | None


class JobResume(JobAction):
    worker: WorkerState


class JobDeleted(BaseModel):
    id: int
    deleted: bool
    folder_removed: bool
    attempts_kept: bool
