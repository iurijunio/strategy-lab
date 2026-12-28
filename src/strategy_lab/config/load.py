from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

from pydantic import BaseModel

from strategy_lab.config.instruments import (
    instrument_not_found,
    is_instrument_config,
)
from strategy_lab.config.paths import factory_path, user_path
from strategy_lab.config.read import parse_config_text, read_config_file
from strategy_lab.config.selection import model_for
from strategy_lab.config.validate import validate_config, validate_user_data


@dataclass(frozen=True)
class FieldValue:
    value: Any
    origin: Literal["user", "factory"]


@dataclass(frozen=True)
class LoadedConfig:
    name: str
    model: BaseModel | None
    fields: Mapping[str, FieldValue]


def load_factory_model(root: Path, name: str) -> BaseModel:
    factory_label = f"configs/defaults/{name}.json"
    factory_data = read_config_file(factory_path(root, name), file=factory_label)
    return validate_config(name, factory_data, file=factory_label)


def load_config(root: Path, name: str) -> LoadedConfig:
    model_for(name)
    user_label = f"configs/{name}.json"
    if is_instrument_config(name) and not factory_path(root, name).is_file():
        user_data = read_config_file(
            user_path(root, name), file=user_label, missing_ok=True
        )
        if user_data is None:
            raise instrument_not_found(name)
        return loaded_from_data(root, name, user_data, file=user_label)
    user_data = (
        read_config_file(user_path(root, name), file=user_label, missing_ok=True) or {}
    )
    return loaded_from_data(root, name, user_data, file=user_label)


def loaded_from_data(
    root: Path,
    name: str,
    user_data: Mapping[str, Any],
    *,
    file: str,
) -> LoadedConfig:
    user_only = is_instrument_config(name) and not factory_path(root, name).is_file()
    if user_only:
        model = validate_config(name, dict(user_data), file=file)
    else:
        factory_model = load_factory_model(root, name)
        model = validate_user_data(name, factory_model, user_data, file=file)
    model_cls = type(model)
    origins = {
        field: "user" if user_only or field in user_data else "factory"
        for field in model_cls.model_fields
    }
    fields = MappingProxyType(
        {
            field: FieldValue(getattr(model, field), origins[field])
            for field in model_cls.model_fields
        }
    )
    return LoadedConfig(name=name, model=model, fields=fields)
