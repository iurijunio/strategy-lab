from typing import Any, Literal

from pydantic import BaseModel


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
