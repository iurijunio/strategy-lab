from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.plan import plan_payload, search_plan


def run_search(args: Namespace, root: Path) -> dict[str, Any]:
    if args.search_command == "plan":
        plan = search_plan(root, args.strategy, args.instrument)
        return plan_payload(plan)
    raise SlabError(
        "usage_error",
        f"Unknown search command '{args.search_command}'.",
        "Run 'slab search --help' for available commands.",
    )
