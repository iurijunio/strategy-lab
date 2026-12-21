from pydantic import BaseModel, ConfigDict, Field, field_validator


class DeviceConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    max_parallel_jobs: int = Field(
        ge=1,
        description="Maximum number of jobs allowed to run at the same time.",
        examples=[4],
    )
    max_memory_mb: int = Field(
        ge=1,
        description="Maximum memory, in megabytes, available to the program.",
        examples=[2048],
    )
    data_path: str = Field(
        description="Folder that stores candles and databases. Relative paths start at the project root.",
        examples=["storage"],
    )

    @field_validator("data_path")
    @classmethod
    def data_path_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must contain at least one non-whitespace character")
        return value


CONFIG_MODELS: dict[str, type[BaseModel]] = {
    "device": DeviceConfig,
}
