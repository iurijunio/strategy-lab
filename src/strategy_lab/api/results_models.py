from pydantic import BaseModel

from strategy_lab.api.models import WorkerState
from strategy_lab.api.queue_models import JobFamily


class WindowModel(BaseModel):
    start: str
    end: str
    close: str


class LineItem(BaseModel):
    id: str
    family_id: str | None
    round: int
    round_key: str
    timeframe: str
    direction: str
    stop_type: str
    target_type: str
    exit_mode: str
    parameters: dict[str, int | float]
    stop: int | float
    target: int | float
    window: WindowModel
    weekdays: list[str]
    trades: int
    net: float
    drawdown: float
    best_fr: float
    median_fr: float
    members: int
    good_marker: bool
    to_scan: bool
    reason: str | None


class LinesResponse(BaseModel):
    task_id: int
    strategy: str
    instrument: str
    rounds_finished: int
    rounds_total: int | None
    total_lines: int
    page: int
    page_size: int
    total_pages: int
    lines: list[LineItem]


class RangeModel(BaseModel):
    min: int | float
    max: int | float


class FamilyRanges(BaseModel):
    parameters: dict[str, RangeModel]
    stop: dict[str, RangeModel]
    target: RangeModel


class FamilyItem(BaseModel):
    id: str
    timeframe: str
    rounds: list[int]
    directions: list[str]
    stop_types: list[str]
    target_types: list[str]
    exit_modes: list[str]
    lines: int
    best_fr: int | float
    median_fr: int | float
    ranges_to_test: FamilyRanges
    windows: list[WindowModel]
    weekday_groups: list[list[str]]
    cover_line: LineItem


class FamiliesResponse(BaseModel):
    task_id: int
    strategy: str
    instrument: str
    rounds_finished: int
    rounds_total: int | None
    total_families: int
    page: int
    page_size: int
    total_pages: int
    families: list[FamilyItem]


class FamilyRedoResponse(BaseModel):
    id: int
    families: list[JobFamily]
    worker: WorkerState


class CheckNumbers(BaseModel):
    trades: int
    net: float
    drawdown: float
    best_fr: float


class LineCheck(BaseModel):
    result: str
    code_changed: bool
    stored: CheckNumbers
    recomputed: CheckNumbers


class LineTrade(BaseModel):
    number: int
    side: str
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    stop_price: float | None
    target_price: float | None
    exit_reason: str
    ambiguous: bool
    gross: float
    costs: float
    net: float
    mae: float
    mfe: float


class EquityPoint(BaseModel):
    time: str
    net_total: float
    drawdown: float


class OpenedLine(BaseModel):
    line: LineItem
    check: LineCheck
    trades: list[LineTrade]
    equity: list[EquityPoint]
