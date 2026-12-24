import json
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ValidationError
from pydantic.fields import FieldInfo

from strategy_lab.config.checks import post_validate_config, pre_validate_config
from strategy_lab.config.merge import merge_data
from strategy_lab.config.selection import model_for
from strategy_lab.errors import SlabError


def validate_config(name: str, data: Mapping[str, Any], *, file: str) -> BaseModel:
    model_cls = model_for(name)
    _check_fields(model_cls, data, file=file)
    pre_validate_config(name, dict(data), file=file)
    model = _validate_model(model_cls, data, file=file)
    post_validate_config(name, model, dict(data), file=file)
    return model


def validate_model_values(
    model_cls: type[BaseModel], data: Mapping[str, Any], *, file: str
) -> BaseModel:
    _check_fields(model_cls, data, file=file)
    return _validate_model(model_cls, data, file=file)


def _check_fields(
    model_cls: type[BaseModel], data: Mapping[str, Any], *, file: str
) -> None:
    known = model_cls.model_fields
    for key in data:
        if key not in known:
            raise SlabError(
                "config_unknown_field",
                f"Unknown field '{key}' in '{file}'.",
                f"Allowed fields: {', '.join(known)}.",
                file=file,
                field=key,
            )
    for field, info in known.items():
        if info.is_required() and field not in data:
            raise SlabError(
                "config_invalid_value",
                f"Missing required field '{field}' in '{file}'.",
                "Add every field with a valid value.",
                file=file,
                field=field,
            )


def _validate_model(
    model_cls: type[BaseModel], data: Mapping[str, Any], *, file: str
) -> BaseModel:
    known = model_cls.model_fields
    try:
        model = model_cls.model_validate(dict(data))
    except ValidationError as exc:
        error = exc.errors()[0]
        field = _error_field(error["loc"], error["type"])
        info = known.get(field.split(".")[0]) if field else None
        raise SlabError(
            "config_invalid_value",
            _value_message(field, error["msg"], file),
            _value_hint(info),
            file=file,
            field=field,
        ) from None
    return model


def validate_user_data(
    name: str,
    factory_model: BaseModel,
    user_data: Mapping[str, Any],
    *,
    file: str,
) -> BaseModel:
    factory_data = factory_model.model_dump(by_alias=True, exclude_none=True)
    merged = merge_data(factory_data, dict(user_data))
    return validate_config(name, merged, file=file)


def _error_field(loc, error_type: str) -> str | None:
    parts = [
        str(part) for part in loc if not isinstance(part, int) and str(part) != "[key]"
    ]
    if (
        len(parts) > 1
        and error_type.endswith("_type")
        and parts[-1]
        in {
            "int",
            "float",
            "str",
            "bool",
            "none",
        }
    ):
        parts = parts[:-1]
    if not parts:
        return None
    return ".".join(parts)


def _value_message(field: str | None, reason: str, file: str) -> str:
    if field is None:
        return f"Invalid configuration value in '{file}': {reason}."
    return f"Invalid value for field '{field}' in '{file}': {reason}."


def _value_hint(info: FieldInfo | None) -> str:
    if info is None:
        return "Use a valid value for the configuration."
    description = info.description or "Check the field rules."
    examples = info.examples or []
    if not examples:
        return f"Expected: {description}"
    example = json.dumps(examples[0], ensure_ascii=False)
    return f"Expected: {description} Example: {example}."
