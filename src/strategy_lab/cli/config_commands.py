import json
from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab.config import store
from strategy_lab.config.instruments import (
    instrument_file_exists,
    instrument_names,
    instrument_not_found,
    is_instrument_config,
)
from strategy_lab.config.load import LoadedConfig, load_config, model_for
from strategy_lab.config.models import CONFIG_MODELS
from strategy_lab.config.paths import factory_path, user_path
from strategy_lab.errors import SlabError


def run_config(args: Namespace, root: Path) -> dict[str, Any]:
    action = args.config_command
    if action == "list":
        return list_configs(root)
    if action == "show":
        return show_config(root, args.name)
    if action == "set":
        return set_config(root, args.name, args.field, args.value)
    if action == "reset":
        return reset_config_command(root, args.name, args.field)
    if action == "schema":
        return schema_config(root, args.name)
    raise SlabError(
        "usage_error",
        f"Unknown config command '{action}'.",
        "Run 'slab config --help' for available commands.",
    )


def list_configs(root: Path) -> dict[str, Any]:
    configs = [
        {
            "name": name,
            "factory_file": f"configs/defaults/{name}.json",
            "user_file": f"configs/{name}.json",
            "user_file_exists": user_path(root, name).exists(),
        }
        for name in CONFIG_MODELS
    ]
    for instrument in instrument_names(root):
        name = f"instruments/{instrument}"
        factory = factory_path(root, name)
        configs.append(
            {
                "name": name,
                "factory_file": (
                    f"configs/defaults/{name}.json" if factory.is_file() else None
                ),
                "user_file": f"configs/{name}.json",
                "user_file_exists": user_path(root, name).exists(),
            }
        )
    configs.sort(key=lambda item: item["name"])
    return {"configs": configs}


def show_config(root: Path, name: str) -> dict[str, Any]:
    return _payload(load_config(root, name))


def schema_config(root: Path, name: str) -> dict[str, Any]:
    model_cls = model_for(name)
    if is_instrument_config(name) and not instrument_file_exists(root, name):
        raise instrument_not_found(name)
    return model_cls.model_json_schema()


def set_config(root: Path, name: str, field: str, raw_value: str) -> dict[str, Any]:
    value = _parse_value(name, field, raw_value)
    return _payload(store.set_value(root, name, field, value))


def reset_config_command(root: Path, name: str, field: str | None) -> dict[str, Any]:
    if field is None:
        loaded = store.reset_config(root, name)
    else:
        loaded = store.reset_value(root, name, field)
    return _payload(loaded)


def _parse_value(name: str, field: str, text: str) -> Any:
    model_cls = model_for(name)
    info = model_cls.model_fields.get(field)
    if info is not None and info.annotation is str:
        return text
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return text


def _payload(loaded: LoadedConfig) -> dict[str, Any]:
    fields = {}
    if loaded.model is not None:
        model_cls = type(loaded.model)
        for field, entry in loaded.fields.items():
            info = model_cls.model_fields[field]
            examples = info.examples or []
            fields[field] = {
                "value": entry.value,
                "origin": entry.origin,
                "description": info.description or "",
                "example": examples[0] if examples else None,
            }
    return {"name": loaded.name, "fields": fields}
