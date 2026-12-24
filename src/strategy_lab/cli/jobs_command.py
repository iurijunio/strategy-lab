import sys
from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab.cli.text import (
    render_jobs_list_text,
    render_jobs_show_text,
    terminal_width,
    write_text,
)
from strategy_lab.jobs.manage.control import (
    cancel_job,
    pause_job,
    resume_job,
    wait_job,
)
from strategy_lab.jobs.manage.remove import delete_job
from strategy_lab.jobs.manage.view import list_jobs, show_job
from strategy_lab.errors import SlabError


def run_jobs(args: Namespace, root: Path) -> dict[str, Any] | None:
    action = args.jobs_command
    if action == "list":
        payload = list_jobs(root)
        if getattr(args, "text", False):
            write_text(sys.stdout, render_jobs_list_text(payload, terminal_width()))
            return None
        return payload
    if action == "show":
        payload = show_job(root, args.task)
        if getattr(args, "text", False):
            write_text(sys.stdout, render_jobs_show_text(payload, terminal_width()))
            return None
        return payload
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
            on_notice=lambda message: write_text(sys.stderr, message + "\n"),
        )
    if action == "delete":
        return delete_job(root, args.task)
    raise SlabError(
        "usage_error",
        f"Unknown jobs command '{action}'.",
        "Run 'slab jobs --help' for available commands.",
    )
