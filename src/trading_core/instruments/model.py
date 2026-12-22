from decimal import Decimal
from pathlib import PureWindowsPath
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator


class Instrument(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    source_folder: str = Field(
        description="Single folder name of the asset in the source data.",
        examples=["ALPHA_P"],
    )
    source_symbol: str = Field(
        description="Symbol expected inside the source files.",
        examples=["ALPHA$P"],
    )
    price_scale: int = Field(
        ge=1,
        description="Integer scale applied to prices; stored price equals price times scale.",
        examples=[1, 100],
    )
    tick_size: int | float = Field(
        description="Minimum price step in points; greater than zero, and must fit the price scale.",
        examples=[0.25, 5],
    )
    point_value: int | float = Field(
        description="Money per point per contract; greater than zero.",
        examples=[0.5, 2.5],
    )
    currency: str = Field(
        pattern=r"^[A-Z]{3}$",
        description="Currency code with three uppercase letters.",
        examples=["USD"],
    )
    timezone: str = Field(
        description="Time zone name known by the zoneinfo database.",
        examples=["UTC"],
    )
    clock_offset_minutes: int = Field(
        gt=-1440,
        lt=1440,
        description="Minutes added to local time; may be negative, absolute value below one day.",
        examples=[0, 120, -180],
    )
    brokerage: int | float = Field(
        description="Brokerage per contract on each side; zero or more.",
        examples=[0.0, 0.5],
    )
    fees: int | float = Field(
        description="Exchange fees per contract on each side; zero or more.",
        examples=[0.0, 0.25],
    )
    slippage_ticks: int = Field(
        ge=0,
        description="Ticks lost on each side; zero or more.",
        examples=[0, 1],
    )
    holdout_months: int = Field(
        ge=1,
        description="Number of calendar months kept out of mining; one or more.",
        examples=[3, 6],
    )

    @field_validator("source_folder")
    @classmethod
    def source_folder_is_single_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        if value in {".", ".."} or "/" in value or "\\" in value:
            raise ValueError("must be a single folder name")
        if PureWindowsPath(value).drive:
            raise ValueError("must be a single folder name")
        return value

    @field_validator("source_symbol")
    @classmethod
    def source_symbol_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("tick_size", "point_value", "brokerage", "fees", mode="before")
    @classmethod
    def finite_number(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("must be a number")
        if isinstance(value, float) and (
            value != value or value in {float("inf"), float("-inf")}
        ):
            raise ValueError("must be finite")
        return value

    @field_validator("tick_size")
    @classmethod
    def tick_size_valid(cls, value: int | float, info: ValidationInfo) -> int | float:
        if value <= 0:
            raise ValueError("must be greater than zero")
        scale = info.data.get("price_scale")
        if scale is not None:
            steps = Decimal(str(value)) * Decimal(scale)
            if steps != steps.to_integral_value():
                raise ValueError("times price_scale must be an integer")
        return value

    @field_validator("point_value")
    @classmethod
    def point_value_positive(cls, value: int | float) -> int | float:
        if value <= 0:
            raise ValueError("must be greater than zero")
        return value

    @field_validator("brokerage", "fees")
    @classmethod
    def cost_not_negative(cls, value: int | float) -> int | float:
        if value < 0:
            raise ValueError("must be zero or more")
        return value

    @field_validator("timezone")
    @classmethod
    def timezone_exists(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise ValueError("must be a known time zone name")
        return value

    @property
    def tick_in_stored_units(self) -> int:
        return int(Decimal(str(self.tick_size)) * Decimal(self.price_scale))
