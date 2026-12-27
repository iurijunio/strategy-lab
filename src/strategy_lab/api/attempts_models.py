from pydantic import BaseModel, ConfigDict, Field

_INT64_MAX = 2**63 - 1


class AttemptItem(BaseModel):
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


class AttemptsTotals(BaseModel):
    tests: int
    regions_evaluated: int
    tests_without_acceptable_region: int
    sharpe_count: int


class AttemptsResponse(BaseModel):
    attempts: list[AttemptItem]
    total: int
    total_pages: int
    page: int
    page_size: int
    strategy: str | None
    instrument: str | None
    totals: AttemptsTotals


class AttemptDeleteRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: int | None = Field(default=None, ge=1, le=_INT64_MAX)
    strategy: str | None = None
    instrument: str | None = None
    confirm: bool = False


class AttemptsDeleted(BaseModel):
    deleted: int
    effect: str
