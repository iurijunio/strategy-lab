import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

from strategy_lab.config.instruments import (
    instrument_not_found,
    is_instrument_config,
)
from strategy_lab.config.load import (
    LoadedConfig,
    load_config,
    load_factory_model,
    model_for,
    read_config_file,
    validate_config,
    validate_user_data,
)
from strategy_lab.config.paths import factory_path, user_path
from strategy_lab.errors import SlabError


def set_value(root: Path, name: str, field: str, value: Any) -> LoadedConfig:
    user_label = f"configs/{name}.json"
    _check_field(name, field, file=user_label)
    if is_instrument_config(name) and not factory_path(root, name).is_file():
        current = read_config_file(
            user_path(root, name), file=user_label, missing_ok=True
        )
        if current is None:
            raise instrument_not_found(name)
        candidate = dict(current)
        candidate[field] = value
        validate_config(name, candidate, file=user_label)
    else:
        factory_model = load_factory_model(root, name)
        current = _read_user(root, name, user_label)
        candidate = dict(current)
        candidate[field] = value
        validate_user_data(name, factory_model, candidate, file=user_label)
    path = user_path(root, name)
    _atomic_write(path, candidate, file=user_label)
    return load_config(root, name)


def reset_value(root: Path, name: str, field: str) -> LoadedConfig:
    user_label = f"configs/{name}.json"
    _check_field(name, field, file=user_label)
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
    if field not in current:
        validate_user_data(name, factory_model, current, file=user_label)
        return load_config(root, name)
    candidate = {key: item for key, item in current.items() if key != field}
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


def _check_field(name: str, field: str, *, file: str) -> None:
    model_cls = model_for(name)
    if field not in model_cls.model_fields:
        raise SlabError(
            "config_unknown_field",
            f"Unknown field '{field}' in '{file}'.",
            f"Allowed fields: {', '.join(model_cls.model_fields)}.",
            file=file,
            field=field,
        )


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
