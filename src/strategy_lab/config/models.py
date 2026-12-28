import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from strategy_lab.config.origins import is_ip_or_localhost, is_valid_origin
from strategy_lab.config.ranges import BareRange, FullRange
from trading_core.instruments.model import Instrument

FRACTION_PATTERN = re.compile(r"[0-9]+/[0-9]+")


class DeviceConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    max_parallel_jobs: int = Field(
        ge=1,
        description="Maximum number of jobs allowed to run at the same time.",
        examples=[4],
    )
    max_memory_mb: int = Field(
        ge=1,
        description="Maximum memory, in megabytes (1 MB = 1024 * 1024 bytes), available to the program.",
        examples=[2048],
    )
    data_path: str = Field(
        description="Folder that stores candles and databases. Relative paths start at the project root.",
        examples=["storage"],
    )
    cores: int = Field(
        ge=1,
        description="Number of processor cores the automatic search may use.",
        examples=[4],
    )
    signal_cache_mb: int = Field(
        ge=0,
        description="Memory, in megabytes (1 MB = 1024 * 1024 bytes), allowed for reusing computed signals.",
        examples=[128],
    )

    @field_validator("data_path")
    @classmethod
    def data_path_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must contain at least one non-whitespace character")
        return value


class DeviceAutoConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    cores_fraction: str = Field(
        description="Fraction of available processor cores used to create configs/device.json, written as numerator/denominator.",
        examples=["2/3"],
    )
    memory_fraction: str = Field(
        description="Fraction of total RAM used to create max_memory_mb, written as numerator/denominator.",
        examples=["1/4"],
    )
    min_cores: int = Field(
        ge=1,
        description="Smallest cores value written when creating configs/device.json.",
        examples=[1],
    )
    min_memory_mb: int = Field(
        ge=1,
        description="Smallest max_memory_mb value written when creating configs/device.json; 1 MB = 1024 * 1024 bytes.",
        examples=[1024],
    )

    @field_validator("cores_fraction", "memory_fraction")
    @classmethod
    def fraction_valid(cls, value: str) -> str:
        message = "must be a positive fraction written as numerator/denominator"
        if FRACTION_PATTERN.fullmatch(value) is None:
            raise ValueError(message)
        numerator, denominator = (int(part) for part in value.split("/"))
        if numerator <= 0 or denominator <= 0:
            raise ValueError(message)
        return value


class ImportConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    source_path: str = Field(
        description="Folder with the source candles. Relative paths start at the project root.",
        examples=["data/source"],
    )

    @field_validator("source_path")
    @classmethod
    def source_path_valid(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must contain at least one non-whitespace character")
        if "\x00" in value:
            raise ValueError("must not contain a null character")
        return value


class SearchConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    directions: list[str] = Field(
        description="Directions covered by the search: long, short or both.",
        examples=[["long", "short", "both"]],
    )
    stop_types: list[str] = Field(
        description="Stop types covered by the search: points or percent.",
        examples=[["points", "percent"]],
    )
    stop_percent: BareRange = Field(
        description="Range of stop size as a percentage of price.",
        examples=[{"from": 0.08, "to": 1.0, "step": "25%"}],
    )
    target_types: list[str] = Field(
        description="Target types covered by the search.",
        examples=[["stop_multiple"]],
    )
    target_multiple: BareRange = Field(
        description="Range of target size as a multiple of the stop.",
        examples=[{"from": 0.5, "to": 6.0, "step": 0.5}],
    )
    time_step_minutes: int = Field(
        ge=1,
        description="Spacing, in minutes, between entry times tested in a round.",
        examples=[30],
    )
    min_weekdays: int = Field(
        ge=1,
        le=7,
        description="Smallest weekday group tested, in days.",
        examples=[2],
    )
    max_tests_per_round: int = Field(
        ge=1,
        description="Maximum number of distinct tests allowed in one round.",
        examples=[100000],
    )
    max_tests_without_new: int = Field(
        ge=0,
        description="Consecutive tests without a new find that end the round; zero disables it.",
        examples=[50000],
    )
    batch_size: int = Field(
        ge=1,
        description="Number of tests in each batch, equal on every device.",
        examples=[216],
    )
    stop_bins: int = Field(
        ge=1,
        description="Number of stop divisions in the search archive.",
        examples=[3],
    )
    target_bins: int = Field(
        ge=1,
        description="Number of target divisions in the search archive.",
        examples=[3],
    )
    parameter_bins: int = Field(
        ge=1,
        description="Number of divisions per parameter in the search archive.",
        examples=[2],
    )
    max_split_parameters: int = Field(
        ge=0,
        description="At most this many parameters split the archive cells; above it only main parameters do.",
        examples=[3],
    )
    good_region_min_trades: int = Field(
        ge=1,
        description="Minimum number of trades for a region to be good.",
        examples=[400],
    )
    good_region_min_fr: int | float = Field(
        gt=0,
        description="Minimum FR value for a good region to be stored.",
        examples=[2.0],
    )
    near_copy_max_steps: int = Field(
        ge=0,
        description="Maximum distance in steps between near-copy configurations.",
        examples=[2],
    )
    good_marker_min_members: int = Field(
        ge=1,
        description="Minimum number of members to mark a cluster as good.",
        examples=[3],
    )
    seed_min_fr: int | float = Field(
        gt=0,
        description="FR value of the best member needed to send a line to the sweep.",
        examples=[5.0],
    )
    family_min_equal_trades: int | float = Field(
        default=0.7,
        gt=0,
        le=1,
        description="Minimum share of equal trades over the union for a line to join a family.",
        examples=[0.7],
    )


class InstrumentSheet(Instrument):
    timeframes: list[str] | None = Field(
        default=None,
        description="Graphic timeframes tested for this asset, written as M followed by minutes.",
        examples=[["M1", "M5", "M30"]],
    )
    trading_days: list[str] | None = Field(
        default=None,
        description="Weekdays allowed for trading, from mon to sun.",
        examples=[["mon", "tue", "wed", "thu", "fri"]],
    )
    first_entry_time: str | None = Field(
        default=None,
        description="Earliest entry window start, in HH:MM format.",
        examples=["HH:MM"],
    )
    last_entry_time: str | None = Field(
        default=None,
        description="Latest entry window end, in HH:MM format.",
        examples=["HH:MM"],
    )
    forced_close_time: str | None = Field(
        default=None,
        description="Latest forced close time, in HH:MM format, not before last_entry_time.",
        examples=["HH:MM"],
    )
    stop_points: dict[str, BareRange] | None = Field(
        default=None,
        description="Stop range in points with a default range and optional ranges per timeframe.",
        examples=[{"default": {"from": 100, "to": 1400, "step": "25%"}}],
    )

    @field_validator(
        "timeframes",
        "trading_days",
        "first_entry_time",
        "last_entry_time",
        "forced_close_time",
        "stop_points",
        mode="before",
    )
    @classmethod
    def reject_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("must not be null; remove the field instead")
        return value


class StrategyConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    exit_modes: list[str] = Field(
        description="Exit modes covered by the strategy search.",
        examples=[["opposite_signal", "no_signal_exit", "reverse"]],
    )
    instruments: dict[str, dict[str, dict[str, FullRange]]] = Field(
        description="For each asset and strategy parameter, a default range and optional ranges per timeframe.",
        examples=[
            {
                "alpha": {
                    "size": {
                        "default": {
                            "from": 5,
                            "to": 400,
                            "step": "10%",
                            "test_zero": False,
                        }
                    }
                }
            }
        ],
    )
    main_parameters: list[str] | None = Field(
        default=None,
        description="Main strategy parameters used when the number of parameters exceeds the split limit.",
        examples=[["first_parameter", "second_parameter"]],
    )

    @field_validator("main_parameters", mode="before")
    @classmethod
    def main_parameters_not_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("must be a list; remove the field instead")
        return value


class ApiConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    host: str = Field(
        description="Address the API listens on: localhost or an IP address.",
        examples=["127.0.0.1"],
    )
    port: int = Field(
        ge=1,
        le=65535,
        description="TCP port the API listens on.",
        examples=[8765],
    )
    allowed_origins: list[str] = Field(
        description="Extra web origins allowed to call the API: exact http or https origin, without path or wildcard.",
        examples=[["http://localhost:5173"]],
    )

    @field_validator("host")
    @classmethod
    def host_valid(cls, value: str) -> str:
        if not is_ip_or_localhost(value):
            raise ValueError("must be localhost or an IP address")
        return value

    @field_validator("allowed_origins")
    @classmethod
    def origins_valid(cls, value: list[str]) -> list[str]:
        for origin in value:
            if not is_valid_origin(origin):
                raise ValueError(
                    f"invalid origin '{origin}': use http or https with host and optional port, without path or wildcard"
                )
        return value


CONFIG_MODELS: dict[str, type[BaseModel]] = {
    "api": ApiConfig,
    "device": DeviceConfig,
    "import": ImportConfig,
    "search": SearchConfig,
}
