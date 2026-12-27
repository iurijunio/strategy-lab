from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from types import MappingProxyType
from typing import Any

from strategy_lab.config.files import atomic_write, delete_file, read_user
from strategy_lab.config.instruments import (
    instrument_not_found,
    is_instrument_config,
)
from strategy_lab.config.load import (
    LoadedConfig,
    load_config,
    load_factory_model,
    loaded_from_data,
)
from strategy_lab.config.lock import config_lock
from strategy_lab.config.paths import factory_path, user_path
from strategy_lab.config.read import read_config_file
from strategy_lab.config.selection import model_for
from strategy_lab.config.validate import validate_config, validate_user_data
from strategy_lab.errors import SlabError


def set_value(root: Path, name: str, field: str, value: Any) -> LoadedConfig:
    user_label = f"configs/{name}.json"
    parts = _check_field(name, field, file=user_label)
    return _write_fields(root, name, user_label, [(parts, value)])


def patch_values(root: Path, name: str, changes: Mapping[str, Any]) -> LoadedConfig:
    user_label = f"configs/{name}.json"
    model_for(name)
    edits: list[tuple[list[str], Any]] = [
        ([field], value) for field, value in changes.items()
    ]
    if not edits:
        return load_config(root, name)
    return _write_fields(root, name, user_label, edits)


def preview_values(root: Path, name: str, changes: Mapping[str, Any]) -> LoadedConfig:
    model_for(name)
    user_label = f"configs/{name}.json"
    if not changes:
        return load_config(root, name)
    edits = [([field], value) for field, value in changes.items()]
    candidate = _prepare_fields(root, name, user_label, edits)
    return loaded_from_data(root, name, candidate, file=user_label)


def reset_value(root: Path, name: str, field: str) -> LoadedConfig:
    user_label = f"configs/{name}.json"
    parts = _check_field(name, field, file=user_label)
    return _reset_paths(root, name, user_label, [parts], field)


def reset_values(root: Path, name: str, fields: Sequence[str]) -> LoadedConfig:
    user_label = f"configs/{name}.json"
    model_cls = model_for(name)
    removals: list[list[str]] = []
    for field in fields:
        if field not in model_cls.model_fields:
            raise unknown_field_error(model_cls, field, file=user_label)
        removals.append([field])
    if not removals:
        return load_config(root, name)
    return _reset_paths(root, name, user_label, removals, fields[0])


def reset_config(root: Path, name: str) -> LoadedConfig:
    model_for(name)
    user_label = f"configs/{name}.json"
    path = user_path(root, name)
    if is_instrument_config(name) and not factory_path(root, name).is_file():
        if not path.is_file():
            raise instrument_not_found(name)
        with config_lock(root):
            if not path.is_file():
                raise instrument_not_found(name)
            delete_file(path, file=user_label)
            return LoadedConfig(name=name, model=None, fields=MappingProxyType({}))
    with config_lock(root):
        load_factory_model(root, name)
        delete_file(path, file=user_label)
        return load_config(root, name)


def _write_fields(
    root: Path, name: str, user_label: str, edits: list[tuple[list[str], Any]]
) -> LoadedConfig:
    path = user_path(root, name)
    user_only = is_instrument_config(name) and not factory_path(root, name).is_file()
    if user_only and not path.is_file():
        raise instrument_not_found(name)
    with config_lock(root):
        candidate = _prepare_fields(root, name, user_label, edits)
        atomic_write(path, candidate, file=user_label)
        return load_config(root, name)


def _prepare_fields(
    root: Path, name: str, user_label: str, edits: list[tuple[list[str], Any]]
) -> dict[str, Any]:
    path = user_path(root, name)
    if is_instrument_config(name) and not factory_path(root, name).is_file():
        current = read_config_file(path, file=user_label, missing_ok=True)
        if current is None:
            raise instrument_not_found(name)
        candidate = deepcopy(current)
        for parts, value in edits:
            _set_path(candidate, parts, value)
        validate_config(name, candidate, file=user_label)
        return candidate
    factory_model = load_factory_model(root, name)
    current = read_user(root, name, user_label)
    candidate = deepcopy(current)
    for parts, value in edits:
        _set_path(candidate, parts, value)
    validate_user_data(name, factory_model, candidate, file=user_label)
    return candidate


def _reset_paths(
    root: Path,
    name: str,
    user_label: str,
    removals: list[list[str]],
    field_label: str,
) -> LoadedConfig:
    path = user_path(root, name)
    if is_instrument_config(name) and not factory_path(root, name).is_file():
        if not path.is_file():
            raise instrument_not_found(name)
        with config_lock(root):
            if read_config_file(path, file=user_label, missing_ok=True) is None:
                raise instrument_not_found(name)
            raise _no_factory_value(name, field_label, user_label)
    with config_lock(root):
        candidate = _prepare_reset(root, name, user_label, removals)
        if candidate is None:
            return load_config(root, name)
        if candidate:
            atomic_write(path, candidate, file=user_label)
        else:
            delete_file(path, file=user_label)
        return load_config(root, name)


def _prepare_reset(
    root: Path, name: str, user_label: str, removals: list[list[str]]
) -> dict[str, Any] | None:
    factory_model = load_factory_model(root, name)
    path = user_path(root, name)
    current = read_config_file(path, file=user_label, missing_ok=True)
    if current is None:
        return None
    candidate = deepcopy(current)
    changed = False
    for parts in removals:
        if _delete_path(candidate, parts):
            changed = True
    if not changed:
        validate_user_data(name, factory_model, current, file=user_label)
        return None
    validate_user_data(name, factory_model, candidate, file=user_label)
    return candidate


def _no_factory_value(name: str, field: str, file: str) -> SlabError:
    return SlabError(
        "config_invalid_value",
        f"Field '{field}' has no factory value in '{file}'.",
        f"Field '{field}' has no factory value; use 'slab config set {name} {field} <value>' to change it.",
        file=file,
        field=field,
    )


def _check_field(name: str, field: str, *, file: str) -> list[str]:
    model_cls = model_for(name)
    parts = field.split(".")
    top = parts[0]
    if top not in model_cls.model_fields or any(not part for part in parts):
        raise unknown_field_error(model_cls, field, file=file)
    return parts


def unknown_field_error(model_cls, field: str, *, file: str) -> SlabError:
    return SlabError(
        "config_unknown_field",
        f"Unknown field '{field}' in '{file}'.",
        f"Allowed fields: {', '.join(model_cls.model_fields)}.",
        file=file,
        field=field,
    )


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
