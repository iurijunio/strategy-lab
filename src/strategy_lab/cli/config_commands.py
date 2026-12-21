import json
from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab.config import store
from strategy_lab.config.load import LoadedConfig, load_config, model_for
from strategy_lab.config.models import CONFIG_MODELS
from strategy_lab.config.paths import user_path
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
        return model_for(args.name).model_json_schema()
    raise SlabError(
        "usage_error",
        f"Unknown config command '{action}'.",
        "Run 'slab config --help' for available commands.",
    )


def list_configs(root: Path) -> dict[str, Any]:
    configs = []
    for name in CONFIG_MODELS:
        configs.append(
            {
                "name": name,
                "factory_file": f"configs/defaults/{name}.json",
                "user_file": f"configs/{name}.json",
                "user_file_exists": user_path(root, name).exists(),
            }
        )
    return {"configs": configs}


def show_config(root: Path, name: str) -> dict[str, Any]:
    return _payload(load_config(root, name))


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
    model_cls = type(loaded.model)
    fields = {}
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
