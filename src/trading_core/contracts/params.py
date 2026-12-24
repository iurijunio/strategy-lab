import math
import re
from dataclasses import dataclass

from trading_core.contracts.errors import ContractError

NAME_PATTERN = re.compile(r"^[a-z0-9_]+$")
KINDS = ("signal", "exit")
TYPES = ("int", "float")
STEP_MODES = ("fixed", "relative")


def check_number(
    value: object, value_type: str, field: str, strategy: str | None = None
) -> None:
    def fail(reason: str, message: str) -> None:
        raise ContractError(reason, message, strategy=strategy, field=field)

    if isinstance(value, bool):
        fail("boolean_value", "must be a number, not a boolean")
    if isinstance(value, float) and not math.isfinite(value):
        fail("not_finite", "must be finite")
    if value_type == "int":
        if type(value) is not int:
            reason = "not_integer" if isinstance(value, float) else "wrong_type"
            fail(reason, "must be an integer")
    elif not isinstance(value, (int, float)):
        fail("wrong_type", "must be a number")


def _check_label(value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ContractError("empty_label", "must not be empty", field="label")


@dataclass(frozen=True, slots=True)
class ParamSpec:
    name: str
    label: str
    kind: str
    type: str
    min: int | float
    max: int | float | None
    default: int | float
    step: int | float
    step_mode: str

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or NAME_PATTERN.fullmatch(self.name) is None:
            raise ContractError(
                "invalid_name",
                "must contain only lowercase letters, digits and underscore",
                field="name",
            )
        _check_label(self.label)
        if self.kind not in KINDS:
            raise ContractError(
                "invalid_kind",
                "must be 'signal' or 'exit'",
                field="kind",
            )
        if self.type not in TYPES:
            raise ContractError(
                "invalid_type",
                "must be 'int' or 'float'",
                field="type",
            )
        if self.step_mode not in STEP_MODES:
            raise ContractError(
                "invalid_step_mode",
                "must be 'fixed' or 'relative'",
                field="step_mode",
            )
        check_number(self.min, self.type, "min")
        if self.max is not None:
            check_number(self.max, self.type, "max")
        check_number(self.default, self.type, "default")
        step_type = "float" if self.step_mode == "relative" else self.type
        check_number(self.step, step_type, "step")
        if self.max is not None and self.min > self.max:
            raise ContractError(
                "min_greater_than_max",
                "min must not be greater than max",
                field="min",
            )
        if self.default < self.min or (
            self.max is not None and self.default > self.max
        ):
            raise ContractError(
                "default_out_of_range",
                "default must be between min and max",
                field="default",
            )
        if self.step <= 0:
            raise ContractError(
                "step_not_positive",
                "step must be greater than zero",
                field="step",
            )
