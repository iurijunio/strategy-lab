from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.line_process import open_line
from strategy_lab.jobs.manage.results import export_search_results, search_results
from strategy_lab.jobs.manage.start import start_search
from strategy_lab.mining.planning.plan import plan_payload, search_plan


def run_search(args: Namespace, root: Path) -> dict[str, Any]:
    action = args.search_command
    if action == "plan":
        plan = search_plan(root, args.strategy, args.instrument)
        return plan_payload(plan)
    if action == "start":
        return start_search(root, args.strategy, args.instrument)
    if action == "line":
        return open_line(root, args.task, args.line_id)
    if action == "results":
        return search_results(
            root,
            args.task,
            round_number=args.round_number,
            sweep_only=args.sweep,
            page=args.page,
            page_size=args.page_size,
        )
    if action == "export":
        return export_search_results(
            root,
            args.task,
            args.file,
            round_number=args.round_number,
            sweep_only=args.sweep,
            replace=args.replace,
        )
    raise SlabError(
        "usage_error",
        f"Unknown search command '{action}'.",
        "Run 'slab search --help' for available commands.",
    )
