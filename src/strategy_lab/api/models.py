from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    status: str
    version: str
    platform: str
    restart_required: bool


class DeviceField(BaseModel):
    value: Any
    origin: Literal["user", "factory"]


class DeviceResponse(BaseModel):
    data_path: str
    available_cores: int
    total_memory_mb: int
    device: dict[str, DeviceField]


class ProjectUsage(BaseModel):
    memory_mb: int | None
    cpu_percent: float | None


class DeviceUsage(BaseModel):
    memory_mb: int | None
    total_memory_mb: int | None
    cpu_percent: float | None


class UsageResponse(BaseModel):
    project: ProjectUsage
    device: DeviceUsage


class SearchRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    strategy: str
    instrument: str
    changes: dict[str, Any] = Field(default_factory=dict)
    run: bool = True


class StrategyItem(BaseModel):
    name: str
    label: str
    instruments: list[str]
    parameters: list[str]
    parameter_labels: dict[str, str]
    error: str | None = None


class StrategiesResponse(BaseModel):
    strategies: list[StrategyItem]


class PlanRound(BaseModel):
    key: str
    timeframe: str
    direction: str
    stop_type: str
    target_type: str
    exit_mode: str
    options: dict[str, list[Any]]
    combinations: int


class RemovedCombination(BaseModel):
    combination: dict[str, Any]
    reason: str
    rounds_removed: int


class WarningItem(BaseModel):
    code: str
    message: str


class PlanResponse(BaseModel):
    strategy: str
    instrument: str
    total_rounds: int
    total_combinations: int
    rounds: list[PlanRound]
    removed: list[RemovedCombination]
    warnings: list[WarningItem]


class WorkerLastError(BaseModel):
    code: str
    message: str


class WorkerState(BaseModel):
    state: Literal["stopped", "starting", "running"]
    started_at: str | None
    last_error: WorkerLastError | None


class SearchCreated(BaseModel):
    id: int
    state: str
    total_rounds: int
    warnings: list[WarningItem]
    worker: WorkerState


class ConfigItem(BaseModel):
    name: str
    factory_file: str | None
    user_file: str
    user_file_exists: bool


class ConfigsResponse(BaseModel):
    configs: list[ConfigItem]


class ConfigField(BaseModel):
    value: Any
    origin: Literal["user", "factory"]
    description: str
    example: Any


class ConfigResponse(BaseModel):
    name: str
    fields: dict[str, ConfigField]


class ConfigPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    changes: dict[str, Any]


class ConfigResetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: list[str] | None = None


class InstrumentItem(BaseModel):
    instrument: str
    origin: Literal["factory", "user"]
    searches: list[int]
    error: str | None


class InstrumentsResponse(BaseModel):
    instruments: list[InstrumentItem]


class InstrumentCreateBody(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    instrument: str
    sheet: dict[str, Any]
    ranges_from: str


class InstrumentCreated(BaseModel):
    instrument: str
    origin: Literal["user"]
    strategies: list[str]
    warnings: list[str]


class InstrumentDeleted(BaseModel):
    instrument: str
    deleted_candles: int
    deleted_months: int
    strategies: list[str]
    sheet_deleted: bool
