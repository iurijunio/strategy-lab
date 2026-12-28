from argparse import ArgumentParser
from typing import Any, Callable


def add_search_commands(search, handlers: dict[str, Callable]) -> None:
    handler = handlers["search"]
    actions = search.add_subparsers(
        dest="search_command", required=True, metavar="command"
    )
    plan = actions.add_parser(
        "plan",
        help="Show rounds and combinations without running.",
        description="Show rounds, options and combinations without running.",
    )
    plan.add_argument("strategy", help="Strategy name.")
    plan.add_argument("instrument", help="Instrument name.")
    plan.set_defaults(handler=handler)
    start = actions.add_parser(
        "start",
        help="Queue a search task.",
        description="Check the configuration and queue a search task.",
    )
    start.add_argument("strategy", help="Strategy name.")
    start.add_argument("instrument", help="Instrument name.")
    start.set_defaults(handler=handler)
    line = actions.add_parser(
        "line",
        help="Recompute one line and show its trades and equity.",
        description="Recompute one result line in another process and show its trades and equity.",
    )
    line.add_argument("task", type=int, help="Task id.")
    line.add_argument("line_id", help="Line id, such as 10-532.")
    line.set_defaults(handler=handler)
    results = actions.add_parser(
        "results",
        help="Show the final list in pages.",
        description="Show the final list of a finished or running task in pages.",
    )
    results.add_argument("task", type=int, help="Task id.")
    results.add_argument(
        "--round",
        dest="round_number",
        type=int,
        default=None,
        help="Show only this round number.",
    )
    results.add_argument(
        "--sweep", action="store_true", help="Show only lines marked for the sweep."
    )
    results.add_argument("--page", type=int, default=1, help="Page number.")
    results.add_argument(
        "--page-size", dest="page_size", type=int, default=20, help="Lines per page."
    )
    results.add_argument(
        "--text", action="store_true", help="Print a table for people instead of JSON."
    )
    results.set_defaults(handler=handler)
    export = actions.add_parser(
        "export",
        help="Export the final list as CSV.",
        description="Export the final list as CSV, one round or all.",
    )
    export.add_argument("task", type=int, help="Task id.")
    export.add_argument("file", help="CSV destination file.")
    export.add_argument(
        "--round",
        dest="round_number",
        type=int,
        default=None,
        help="Export only this round number.",
    )
    export.add_argument(
        "--sweep", action="store_true", help="Export only lines marked for the sweep."
    )
    export.add_argument(
        "--replace",
        action="store_true",
        help="Overwrite the destination file if it exists.",
    )
    export.set_defaults(handler=handler)


def add_jobs_commands(jobs, handlers: dict[str, Callable]) -> None:
    handler = handlers["jobs"]
    jobs.set_defaults(handler=handler)
    actions = jobs.add_subparsers(dest="jobs_command", required=True, metavar="command")
    for name, help_text, description in (
        (
            "list",
            "List tasks with their progress.",
            "List tasks in queue order with rounds and progress.",
        ),
        (
            "show",
            "Show one task and its rounds.",
            "Show a task, its rounds and progress.",
        ),
    ):
        parser = actions.add_parser(name, help=help_text, description=description)
        if name == "show":
            parser.add_argument("task", type=int, help="Task id.")
        parser.add_argument(
            "--text",
            action="store_true",
            help="Print a table for people instead of JSON.",
        )
        parser.set_defaults(handler=handler)
    for name, help_text, description in (
        (
            "pause",
            "Pause a queued or running task.",
            "Pause a queued task at once or ask a running task to pause.",
        ),
        (
            "resume",
            "Resume a paused or failed task.",
            "Queue a paused or failed task to continue from the last finished round.",
        ),
        (
            "cancel",
            "Cancel a queued, paused or running task.",
            "Cancel a task at once or ask a running task to stop at the next batch.",
        ),
        (
            "delete",
            "Delete a task and its results.",
            "Delete a task, its pins and its result folder; attempts stay.",
        ),
    ):
        parser = actions.add_parser(name, help=help_text, description=description)
        parser.add_argument("task", type=int, help="Task id.")
        parser.set_defaults(handler=handler)
    wait = actions.add_parser(
        "wait",
        help="Wait for a task to stop running.",
        description="Wait until a task is done, failed, cancelled or paused.",
    )
    wait.add_argument("task", type=int, help="Task id.")
    wait.add_argument(
        "--timeout", type=float, default=None, help="Maximum seconds to wait."
    )
    wait.set_defaults(handler=handler)


def add_attempts_commands(attempts, handlers: dict[str, Callable]) -> None:
    handler = handlers["attempts"]
    attempts.set_defaults(handler=handler)
    actions = attempts.add_subparsers(
        dest="attempts_command", required=True, metavar="command"
    )
    listing = actions.add_parser(
        "list",
        help="List attempt rows in pages.",
        description="List attempt rows in pages with filters and totals.",
    )
    listing.add_argument("--strategy", default=None, help="Filter by strategy.")
    listing.add_argument("--instrument", default=None, help="Filter by instrument.")
    listing.add_argument("--page", type=int, default=1, help="Page number.")
    listing.add_argument(
        "--page-size", dest="page_size", type=int, default=20, help="Rows per page."
    )
    listing.set_defaults(handler=handler)
    deleting = actions.add_parser(
        "delete",
        help="Delete attempt rows by id or filter.",
        description="Delete attempt rows by id or filter; requires --yes to delete.",
    )
    deleting.add_argument(
        "--id",
        dest="attempt_id",
        type=int,
        default=None,
        help="Delete only this attempt id.",
    )
    deleting.add_argument("--strategy", default=None, help="Filter by strategy.")
    deleting.add_argument("--instrument", default=None, help="Filter by instrument.")
    deleting.add_argument("--yes", action="store_true", help="Confirm the deletion.")
    deleting.set_defaults(handler=handler)
