from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab.config.commands import (
    create_config,
    list_configs,
    reset_config,
    reset_field,
    schema_config,
    set_config,
    show_config,
)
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
        if args.field is None:
            return reset_config(root, args.name)
        return reset_field(root, args.name, args.field)
    if action == "schema":
        return schema_config(root, args.name)
    if action == "create":
        return create_config(root, args.name, args.instrument, args.origin)
    raise SlabError(
        "usage_error",
        f"Unknown config command '{action}'.",
        "Run 'slab config --help' for available commands.",
    )
