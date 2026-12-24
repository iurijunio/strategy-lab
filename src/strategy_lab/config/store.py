import json
import os
import tempfile
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from types import MappingProxyType
from typing import Any

from strategy_lab.config.instruments import (
    instrument_file_exists,
    instrument_not_found,
    is_instrument_config,
    is_valid_instrument_name,
)
from strategy_lab.config.load import (
    LoadedConfig,
    load_config,
    load_factory_model,
)
from strategy_lab.config.paths import factory_path, user_path
from strategy_lab.config.read import read_config_file
from strategy_lab.config.selection import model_for
from strategy_lab.config.strategies import is_strategy_config
from strategy_lab.config.validate import validate_config, validate_user_data
from strategy_lab.errors import SlabError


def set_value(root: Path, name: str, field: str, value: Any) -> LoadedConfig:
    user_label = f"configs/{name}.json"
    parts = _check_field(name, field, file=user_label)
    if is_instrument_config(name) and not factory_path(root, name).is_file():
        current = read_config_file(
            user_path(root, name), file=user_label, missing_ok=True
        )
        if current is None:
            raise instrument_not_found(name)
        candidate = deepcopy(current)
        _set_path(candidate, parts, value)
        validate_config(name, candidate, file=user_label)
    else:
        factory_model = load_factory_model(root, name)
        current = _read_user(root, name, user_label)
        candidate = deepcopy(current)
        _set_path(candidate, parts, value)
        validate_user_data(name, factory_model, candidate, file=user_label)
    path = user_path(root, name)
    _atomic_write(path, candidate, file=user_label)
    return load_config(root, name)


def reset_value(root: Path, name: str, field: str) -> LoadedConfig:
    user_label = f"configs/{name}.json"
    parts = _check_field(name, field, file=user_label)
    if is_instrument_config(name) and not factory_path(root, name).is_file():
        current = read_config_file(
            user_path(root, name), file=user_label, missing_ok=True
        )
        if current is None:
            raise instrument_not_found(name)
        raise SlabError(
            "config_invalid_value",
            f"Field '{field}' has no factory value in '{user_label}'.",
            f"Field '{field}' has no factory value; use 'slab config set {name} {field} <value>' to change it.",
            file=user_label,
            field=field,
        )
    factory_model = load_factory_model(root, name)
    path = user_path(root, name)
    current = read_config_file(path, file=user_label, missing_ok=True)
    if current is None:
        return load_config(root, name)
    candidate = deepcopy(current)
    changed = _delete_path(candidate, parts)
    if not changed:
        validate_user_data(name, factory_model, current, file=user_label)
        return load_config(root, name)
    validate_user_data(name, factory_model, candidate, file=user_label)
    if candidate:
        _atomic_write(path, candidate, file=user_label)
    else:
        _delete_file(path, file=user_label)
    return load_config(root, name)


def reset_config(root: Path, name: str) -> LoadedConfig:
    model_for(name)
    user_label = f"configs/{name}.json"
    if is_instrument_config(name) and not factory_path(root, name).is_file():
        path = user_path(root, name)
        if not path.is_file():
            raise instrument_not_found(name)
        _delete_file(path, file=user_label)
        return LoadedConfig(name=name, model=None, fields=MappingProxyType({}))
    load_factory_model(root, name)
    _delete_file(user_path(root, name), file=user_label)
    return load_config(root, name)


def create_strategy_config(
    root: Path, name: str, instrument: str, origin: str
) -> LoadedConfig:
    user_label = f"configs/{name}.json"
    if not is_strategy_config(name):
        raise SlabError(
            "config_invalid_value",
            f"Configuration '{name}' is not a strategy configuration.",
            f"Use 'slab config create strategies/<strategy> --instrument <asset> --from <asset>'.",
            file=user_label,
        )
    if not is_valid_instrument_name(instrument):
        raise SlabError(
            "config_invalid_value",
            f"Invalid instrument name '{instrument}'.",
            "Use lowercase letters, digits and underscore.",
            file=user_label,
            field=f"instruments.{instrument}",
        )
    if not instrument_file_exists(root, f"instruments/{instrument}"):
        raise instrument_not_found(f"instruments/{instrument}")
    loaded = load_config(root, name)
    factory_model = load_factory_model(root, name)
    user_data = _read_user(root, name, user_label)
    model = loaded.model
    if instrument in model.instruments:
        source = (
            user_label
            if isinstance(user_data.get("instruments"), Mapping)
            and instrument in user_data["instruments"]
            else f"configs/defaults/{name}.json"
        )
        raise SlabError(
            "config_invalid_value",
            f"Instrument '{instrument}' already has ranges in '{name}'.",
            "Reset or edit the existing ranges before creating the asset again.",
            file=source,
            field=f"instruments.{instrument}",
        )
    if origin not in model.instruments:
        raise SlabError(
            "config_invalid_value",
            f"Origin instrument '{origin}' has no ranges in '{name}'.",
            "Add ranges for the origin asset or choose another --from value.",
            file=f"configs/defaults/{name}.json",
            field=f"instruments.{origin}",
        )
    origin_ranges = {
        param: {slot: item.model_dump(by_alias=True) for slot, item in slots.items()}
        for param, slots in model.instruments[origin].items()
    }
    candidate = deepcopy(user_data)
    _set_path(candidate, ["instruments", instrument], origin_ranges)
    validate_user_data(name, factory_model, candidate, file=user_label)
    _atomic_write(user_path(root, name), candidate, file=user_label)
    return load_config(root, name)


def _check_field(name: str, field: str, *, file: str) -> list[str]:
    model_cls = model_for(name)
    parts = field.split(".")
    top = parts[0]
    if top not in model_cls.model_fields or any(not part for part in parts):
        raise SlabError(
            "config_unknown_field",
            f"Unknown field '{field}' in '{file}'.",
            f"Allowed fields: {', '.join(model_cls.model_fields)}.",
            file=file,
            field=field,
        )
    return parts


def _set_path(data: dict[str, Any], parts: list[str], value: Any) -> None:
    if len(parts) == 1:
        data[parts[0]] = deepcopy(value)
        return
    child = data.get(parts[0])
    if not isinstance(child, dict):
        child = {}
        data[parts[0]] = child
    _set_path(child, parts[1:], value)


def _delete_path(data: dict[str, Any], parts: list[str]) -> bool:
    key = parts[0]
    if len(parts) == 1:
        if key not in data:
            return False
        del data[key]
        return True
    child = data.get(key)
    if not isinstance(child, dict):
        return False
    changed = _delete_path(child, parts[1:])
    if changed and not child:
        del data[key]
    return changed


def _read_user(root: Path, name: str, file: str) -> dict[str, Any]:
    return read_config_file(user_path(root, name), file=file, missing_ok=True) or {}


def _atomic_write(path: Path, data: Mapping[str, Any], *, file: str) -> None:
    text = json.dumps(dict(data), indent=2, ensure_ascii=False) + "\n"
    temp_path: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_path = tempfile.mkstemp(
            dir=path.parent,
            prefix=f".{path.stem}.",
            suffix=".tmp",
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "internal_error",
            f"Could not write configuration file '{file}': {reason}.",
            "Check that the folder is writable and try again.",
            file=file,
        ) from None
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def _delete_file(path: Path, *, file: str) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "internal_error",
            f"Could not delete configuration file '{file}': {reason}.",
            "Check that the folder is writable and the file is not in use, then try again.",
            file=file,
        ) from None
