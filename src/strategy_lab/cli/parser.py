from argparse import ArgumentParser
from typing import Any, Callable, NoReturn

from strategy_lab.cli.parser_search import (
    add_attempts_commands,
    add_jobs_commands,
    add_search_commands,
)


class _UsageError(Exception):
    pass


class _Parser(ArgumentParser):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["allow_abbrev"] = False
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> NoReturn:
        raise _UsageError(message)


def build_parser(handlers: dict[str, Callable]) -> ArgumentParser:
    parser = _Parser(
        prog="slab",
        description="Day trade strategy mining and validation platform.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    config = commands.add_parser(
        "config",
        help="Manage configuration files.",
        description="Show, change and reset configuration files.",
    )
    config_handler = handlers["config"]
    config.set_defaults(handler=config_handler)
    actions = config.add_subparsers(
        dest="config_command", required=True, metavar="command"
    )
    listing = actions.add_parser(
        "list",
        help="List configuration files.",
        description="List configuration files.",
    )
    listing.set_defaults(handler=config_handler)
    show = actions.add_parser(
        "show",
        help="Show configuration values.",
        description="Show configuration values.",
    )
    show.add_argument("name", help="Configuration name.")
    show.set_defaults(handler=config_handler)
    setting = actions.add_parser(
        "set",
        help="Set a configuration value.",
        description="Set a configuration value.",
    )
    setting.add_argument("name", help="Configuration name.")
    setting.add_argument("field", help="Field to change.")
    setting.add_argument("value", help="New value for the field.")
    setting.set_defaults(handler=config_handler)
    reset = actions.add_parser(
        "reset",
        help="Reset configuration values.",
        description="Reset configuration values.",
    )
    reset.add_argument("name", help="Configuration name.")
    reset.add_argument("field", nargs="?", help="Field to reset; omit for all fields.")
    reset.set_defaults(handler=config_handler)
    schema = actions.add_parser(
        "schema",
        help="Show the configuration JSON Schema.",
        description="Show the configuration JSON Schema.",
    )
    schema.add_argument("name", help="Configuration name.")
    schema.set_defaults(handler=config_handler)
    create = actions.add_parser(
        "create",
        help="Create strategy ranges for another instrument.",
        description="Create strategy ranges for another instrument.",
    )
    create.add_argument("name", help="Strategy configuration name.")
    create.add_argument("--instrument", required=True, help="New instrument asset.")
    create.add_argument(
        "--from", dest="origin", required=True, help="Origin instrument asset."
    )
    create.set_defaults(handler=config_handler)
    doctor = commands.add_parser(
        "doctor",
        help="Check the device environment.",
        description="Check the device environment.",
    )
    doctor.set_defaults(handler=handlers["doctor"])
    candles = commands.add_parser(
        "candles",
        help="Import and manage stored candles.",
        description="Import, list, verify and delete stored candles.",
    )
    candle_handler = handlers["candles"]
    candles.set_defaults(handler=candle_handler)
    candle_actions = candles.add_subparsers(
        dest="candles_command", required=True, metavar="command"
    )
    candles_import = candle_actions.add_parser(
        "import",
        help="Import candles from the source.",
        description="Import candles from the source.",
    )
    candles_import.add_argument("instrument", help="Instrument name.")
    candles_import.add_argument(
        "--all",
        action="store_true",
        dest="read_all",
        help="Read every source year again.",
    )
    candles_import.set_defaults(handler=candle_handler)
    candles_list = candle_actions.add_parser(
        "list",
        help="List stored candles by instrument.",
        description="List stored candles by instrument.",
    )
    candles_list.set_defaults(handler=candle_handler)
    candles_verify = candle_actions.add_parser(
        "verify",
        help="Verify stored candle files.",
        description="Verify stored candle files.",
    )
    candles_verify.add_argument("instrument", help="Instrument name.")
    candles_verify.set_defaults(handler=candle_handler)
    candles_delete = candle_actions.add_parser(
        "delete",
        help="Delete stored candles of an instrument.",
        description="Delete stored candles of an instrument.",
    )
    candles_delete.add_argument("instrument", help="Instrument name.")
    candles_delete.set_defaults(handler=candle_handler)
    search = commands.add_parser(
        "search",
        help="Plan and run the automatic search.",
        description="Show search rounds and combinations, and run searches.",
    )
    search.set_defaults(handler=handlers["search"])
    add_search_commands(search, handlers)
    jobs = commands.add_parser(
        "jobs",
        help="Inspect and control queued tasks.",
        description="List, show and control queued search tasks.",
    )
    add_jobs_commands(jobs, handlers)
    attempts = commands.add_parser(
        "attempts",
        help="Inspect and delete the attempt count.",
        description="List and delete rows of the attempt count.",
    )
    add_attempts_commands(attempts, handlers)
    worker = commands.add_parser(
        "worker",
        help="Run the job queue until it is empty.",
        description="Run queued tasks on this device, one worker per device.",
    )
    worker.set_defaults(handler=handlers["worker"])
    api = commands.add_parser(
        "api",
        help="Start the HTTP API in the foreground.",
        description="Start the HTTP API in the foreground and answer on /api/v1.",
    )
    api.set_defaults(handler=handlers["api"])
    api_actions = api.add_subparsers(dest="api_command", metavar="command")
    startup = api_actions.add_parser(
        "startup",
        help="Turn the API on and off with Windows.",
        description="Turn the API on and off when the user logs on to Windows.",
    )
    startup.set_defaults(handler=handlers["api"])
    startup_actions = startup.add_subparsers(
        dest="startup_command", required=True, metavar="action"
    )
    for action, help_text in (
        ("on", "Start the API when the user logs on to Windows."),
        ("off", "Stop starting the API when the user logs on to Windows."),
        ("status", "Show whether the API starts with Windows."),
    ):
        action_parser = startup_actions.add_parser(
            action, help=help_text, description=help_text
        )
        action_parser.set_defaults(handler=handlers["api"])
    tui = commands.add_parser(
        "tui",
        help="Open the terminal panel.",
        description="Open the terminal panel, starting the API when it is closed.",
    )
    tui.set_defaults(handler=handlers["tui"])
    return parser
