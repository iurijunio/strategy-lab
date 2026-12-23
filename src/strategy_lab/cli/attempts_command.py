from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.attempts import (
    delete_attempts_command,
    list_attempts_command,
)


def run_attempts(args: Namespace, root: Path) -> dict[str, Any]:
    action = args.attempts_command
    if action == "list":
        return list_attempts_command(
            root,
            strategy=args.strategy,
            instrument=args.instrument,
            page=args.page,
            page_size=args.page_size,
        )
    if action == "delete":
        return delete_attempts_command(
            root,
            attempt_id=args.attempt_id,
            strategy=args.strategy,
            instrument=args.instrument,
            yes=args.yes,
        )
    raise SlabError(
        "usage_error",
        f"Unknown attempts command '{action}'.",
        "Run 'slab attempts --help' for available commands.",
    )
