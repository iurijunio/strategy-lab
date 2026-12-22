from collections.abc import Mapping

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import ParamSpec, check_number
from trading_core.contracts.strategy import Number, Strategy


def _fail(
    declaration: Strategy,
    reason: str,
    field: str | None,
    message: str,
) -> None:
    raise ContractError(
        reason,
        message,
        strategy=declaration.name,
        field=field,
    )


def _check_value(declaration: Strategy, param: ParamSpec, value: object) -> Number:
    check_number(value, param.type, param.name, declaration.name)
    if value < param.min or value > param.max:
        _fail(
            declaration,
            "out_of_range",
            param.name,
            f"must be between {param.min} and {param.max}",
        )
    return float(value) if param.type == "float" else value


def resolve_values(
    declaration: Strategy,
    values: Mapping[str, object],
) -> tuple[Number, ...]:
    if not isinstance(values, Mapping):
        _fail(declaration, "invalid_values", None, "values must be a mapping")
    declared = {param.name: param for param in declaration.params}
    for key in values:
        if key not in declared:
            _fail(declaration, "unknown_value", str(key), "unknown parameter value")
    resolved = []
    for param in declaration.params:
        if param.name not in values:
            _fail(declaration, "missing_value", param.name, "value is required")
        resolved.append(_check_value(declaration, param, values[param.name]))
    return tuple(resolved)
