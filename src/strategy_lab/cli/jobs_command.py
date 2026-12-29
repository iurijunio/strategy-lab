import sys
from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab.jobs.manage.control import (
    cancel_job,
    pause_job,
    resume_job,
    wait_job,
)
from strategy_lab.jobs.manage.remove import delete_job
from strategy_lab.jobs.manage.view import list_jobs, show_job
from strategy_lab.errors import SlabError


def run_jobs(args: Namespace, root: Path) -> dict[str, Any]:
    action = args.jobs_command
    if action == "list":
        return list_jobs(root)
    if action == "show":
        return show_job(root, args.task)
    if action == "pause":
        return pause_job(root, args.task)
    if action == "resume":
        return resume_job(root, args.task)
    if action == "cancel":
        return cancel_job(root, args.task)
    if action == "wait":
        return wait_job(
            root,
            args.task,
            timeout=args.timeout,
            on_notice=lambda message: sys.stderr.write(message + "\n"),
        )
    if action == "delete":
        return delete_job(root, args.task)
    raise SlabError(
        "usage_error",
        f"Unknown jobs command '{action}'.",
        "Run 'slab jobs --help' for available commands.",
    )
