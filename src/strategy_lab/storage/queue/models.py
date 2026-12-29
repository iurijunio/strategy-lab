from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

ALLOWED_TRANSITIONS = {
    "queued": frozenset({"running", "paused", "cancelled"}),
    "running": frozenset({"queued", "paused", "done", "failed", "cancelled"}),
    "paused": frozenset({"queued", "cancelled"}),
    "failed": frozenset({"queued"}),
    "done": frozenset(),
    "cancelled": frozenset(),
}
PENDING_REQUESTS = frozenset({"pause", "cancel"})


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Task:
    id: int
    type: str
    strategy: str
    instrument: str
    state: str
    created_at: str
    started_at: str | None
    finished_at: str | None
    pending_request: str | None
    failure_code: str | None
    failure_message: str | None
    configuration: dict[str, Any] | None
    code_signature: str | None
    holdout_cut: str | None
    candle_signature: str | None
    total_rounds: int | None
    result_folder: str | None
    request: dict[str, Any] | None
    click_configuration: dict[str, Any] | None
    run_requested: bool


@dataclass(frozen=True)
class Round:
    task_id: int
    round_number: int
    round_key: str
    state: str
    started_at: str | None
    finished_at: str | None
    summary: dict[str, Any] | None


@dataclass(frozen=True)
class Attempt:
    id: int
    strategy: str
    instrument: str
    attempt_date: str
    task_id: int
    round_number: int
    type: str
    tests: int
    regions_evaluated: int
    tests_without_acceptable_region: int
    sharpe_count: int
    sharpe_mean: float | None
    sharpe_variance: float | None
    sharpe_best: float | None


@dataclass(frozen=True)
class FamilyJoin:
    task_id: int
    timeframe: str
    state: str
    min_equal_trades: float | None
    line_count: int | None
    family_count: int | None
    updated_at: str | None
    failure_code: str | None
    failure_message: str | None


@dataclass(frozen=True)
class CandleFileRef:
    instrument: str
    month: str
    version: int
    relative_path: str
    signature: str
    candle_format_version: int
    candle_count: int
    first_ts: int
    last_ts: int
    price_scale: int
    timezone: str
    clock_offset_minutes: int
