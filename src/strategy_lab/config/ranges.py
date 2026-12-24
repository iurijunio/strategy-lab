from pydantic import BaseModel, ConfigDict, Field, field_validator


class RangeBase(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        frozen=True,
        populate_by_name=True,
    )

    from_: int | float = Field(
        alias="from",
        description="First value of the range, included.",
        examples=[5],
    )
    to: int | float = Field(
        description="Last value of the range, included.",
        examples=[400],
    )
    step: int | float | str = Field(
        description="Fixed positive number, or relative text such as '10%'.",
        examples=["10%", 1],
    )

    @field_validator("from_", "to", "step", mode="before")
    @classmethod
    def reject_boolean(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("must be a number or percentage text, not a boolean")
        return value


class FullRange(RangeBase):
    test_zero: bool = Field(
        default=False,
        description="Also test the filter disabled with value zero.",
        examples=[False],
    )


class BareRange(RangeBase):
    pass

