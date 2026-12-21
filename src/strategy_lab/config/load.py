import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

from pydantic import BaseModel, ValidationError
from pydantic.fields import FieldInfo

from strategy_lab.config.models import CONFIG_MODELS
from strategy_lab.config.paths import factory_path, user_path
from strategy_lab.errors import SlabError


class _DuplicateField(Exception):
    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


class _InvalidConstant(Exception):
    def __init__(self, token: str) -> None:
        super().__init__(token)
        self.token = token


@dataclass(frozen=True)
class FieldValue:
    value: Any
    origin: Literal["user", "factory"]


@dataclass(frozen=True)
class LoadedConfig:
    name: str
    model: BaseModel
    fields: Mapping[str, FieldValue]


def read_config_file(
    path: Path,
    *,
    file: str | None = None,
    missing_ok: bool = False,
) -> dict[str, Any] | None:
    label = file or str(path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        if missing_ok:
            return None
        raise SlabError(
            "config_not_found",
            f"Configuration file '{label}' was not found.",
            "Check the configuration name and that the file exists.",
            file=label,
        ) from None
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "config_invalid_json",
            f"Could not read configuration file '{label}': {reason}.",
            "Check that the file is readable and try again.",
            file=label,
        ) from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SlabError(
            "config_invalid_json",
            f"Configuration file '{label}' is not valid UTF-8.",
            "Save the file with UTF-8 encoding and try again.",
            file=label,
        ) from None
    return parse_config_text(text, file=label)


def parse_config_text(text: str, *, file: str) -> dict[str, Any]:
    if not text.strip():
        raise SlabError(
            "config_invalid_json",
            f"Configuration file '{file}' is empty.",
            "Write a JSON object with at least the fields to override.",
            file=file,
            line=1,
        )
    try:
        data = json.loads(
            text,
            object_pairs_hook=_object_from_pairs,
            parse_constant=_reject_constant,
        )
    except _DuplicateField as duplicate:
        raise SlabError(
            "config_duplicate_field",
            f"Field '{duplicate.field}' appears more than once in '{file}'.",
            "Remove the repeated field and keep a single value.",
            file=file,
            field=duplicate.field,
        ) from None
    except _InvalidConstant as invalid:
        raise SlabError(
            "config_invalid_json",
            f"Invalid JSON constant '{invalid.token}' in '{file}'.",
            "Use standard JSON values only; NaN and Infinity are not allowed.",
            file=file,
        ) from None
    except json.JSONDecodeError as exc:
        raise SlabError(
            "config_invalid_json",
            f"Malformed JSON in '{file}' at line {exc.lineno}, column {exc.colno}: {exc.msg}.",
            "Fix the JSON syntax near the reported position.",
            file=file,
            line=exc.lineno,
        ) from None
    except RecursionError:
        raise SlabError(
            "config_invalid_json",
            f"JSON in '{file}' is nested too deeply.",
            "Reduce the nesting depth of the file.",
            file=file,
        ) from None
    except ValueError as exc:
        raise SlabError(
            "config_invalid_json",
            f"JSON in '{file}' contains an invalid value: {exc}.",
            "Use standard JSON values within usual size limits.",
            file=file,
        ) from None
    if not isinstance(data, dict):
        raise SlabError(
            "config_invalid_json",
            f"Top-level JSON value in '{file}' must be an object.",
            "Wrap the configuration fields in curly braces.",
            file=file,
        )
    return data


def validate_config(name: str, data: Mapping[str, Any], *, file: str) -> BaseModel:
    model_cls = model_for(name)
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
    for field in known:
        if field not in data:
            raise SlabError(
                "config_invalid_value",
                f"Missing required field '{field}' in '{file}'.",
                "Add every field with a valid value.",
                file=file,
                field=field,
            )
    try:
        return model_cls.model_validate(dict(data))
    except ValidationError as exc:
        error = exc.errors()[0]
        field = str(error["loc"][0]) if error["loc"] else None
        info = known.get(field) if field is not None else None
        raise SlabError(
            "config_invalid_value",
            _value_message(field, error["msg"], file),
            _value_hint(info),
            file=file,
            field=field,
        ) from None


def model_for(name: str) -> type[BaseModel]:
    model_cls = CONFIG_MODELS.get(name)
    if model_cls is None:
        raise SlabError(
            "config_not_found",
            f"Unknown configuration '{name}'.",
            f"Available configurations: {', '.join(CONFIG_MODELS)}.",
        )
    return model_cls


def load_factory_model(root: Path, name: str) -> BaseModel:
    factory_label = f"configs/defaults/{name}.json"
    factory_data = read_config_file(factory_path(root, name), file=factory_label)
    return validate_config(name, factory_data, file=factory_label)


def validate_user_data(
    name: str,
    factory_model: BaseModel,
    user_data: Mapping[str, Any],
    *,
    file: str,
) -> BaseModel:
    model_cls = model_for(name)
    effective = {
        field: getattr(factory_model, field) for field in model_cls.model_fields
    }
    effective.update(user_data)
    return validate_config(name, effective, file=file)


def load_config(root: Path, name: str) -> LoadedConfig:
    model_cls = model_for(name)
    factory_model = load_factory_model(root, name)
    user_label = f"configs/{name}.json"
    user_data = (
        read_config_file(user_path(root, name), file=user_label, missing_ok=True) or {}
    )
    model = validate_user_data(name, factory_model, user_data, file=user_label)
    fields = MappingProxyType(
        {
            field: FieldValue(
                value=getattr(model, field),
                origin="user" if field in user_data else "factory",
            )
            for field in model_cls.model_fields
        }
    )
    return LoadedConfig(name=name, model=model, fields=fields)


def _object_from_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateField(key)
        result[key] = value
    return result


def _reject_constant(token: str) -> Any:
    raise _InvalidConstant(token)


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
