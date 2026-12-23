import json
import sys
from argparse import ArgumentParser
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NoReturn, TextIO

from strategy_lab.cli.candles_command import run_candles
from strategy_lab.cli.config_commands import run_config
from strategy_lab.cli.doctor_command import run_doctor
from strategy_lab.cli.search_command import run_search
from strategy_lab.cli.worker_command import run_worker_command
from strategy_lab.config.paths import project_root
from strategy_lab.errors import SlabError


class _UsageError(Exception):
    pass


class _Parser(ArgumentParser):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["allow_abbrev"] = False
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> NoReturn:
        raise _UsageError(message)


def main(argv: Sequence[str] | None = None, root: Path | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
    except _UsageError as exc:
        return _emit_error(_usage_error(str(exc)))
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 0
    except Exception as exc:
        return _emit_error(_internal_error(exc))
    try:
        base_root = root if root is not None else project_root()
        payload = args.handler(args, base_root)
    except SlabError as exc:
        return _emit_error(exc)
    except Exception as exc:
        return _emit_error(_internal_error(exc))
    _write_json(sys.stdout, payload)
    return 0


def _build_parser() -> ArgumentParser:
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
    config.set_defaults(handler=run_config)
    actions = config.add_subparsers(
        dest="config_command", required=True, metavar="command"
    )
    list_parser = actions.add_parser(
        "list",
        help="List configuration files.",
        description="List configuration files.",
    )
    list_parser.set_defaults(handler=run_config)
    show = actions.add_parser(
        "show",
        help="Show configuration values.",
        description="Show configuration values.",
    )
    show.add_argument("name", help="Configuration name.")
    show.set_defaults(handler=run_config)
    set_parser = actions.add_parser(
        "set",
        help="Set a configuration value.",
        description="Set a configuration value.",
    )
    set_parser.add_argument("name", help="Configuration name.")
    set_parser.add_argument("field", help="Field to change.")
    set_parser.add_argument("value", help="New value for the field.")
    set_parser.set_defaults(handler=run_config)
    reset = actions.add_parser(
        "reset",
        help="Reset configuration values.",
        description="Reset configuration values.",
    )
    reset.add_argument("name", help="Configuration name.")
    reset.add_argument("field", nargs="?", help="Field to reset; omit for all fields.")
    reset.set_defaults(handler=run_config)
    schema = actions.add_parser(
        "schema",
        help="Show the configuration JSON Schema.",
        description="Show the configuration JSON Schema.",
    )
    schema.add_argument("name", help="Configuration name.")
    schema.set_defaults(handler=run_config)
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
    create.set_defaults(handler=run_config)
    doctor = commands.add_parser(
        "doctor",
        help="Check the device environment.",
        description="Check the device environment.",
    )
    doctor.set_defaults(handler=run_doctor)
    candles = commands.add_parser(
        "candles",
        help="Import and manage stored candles.",
        description="Import, list, verify and delete stored candles.",
    )
    candles.set_defaults(handler=run_candles)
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
    candles_import.set_defaults(handler=run_candles)
    candles_list = candle_actions.add_parser(
        "list",
        help="List stored candles by instrument.",
        description="List stored candles by instrument.",
    )
    candles_list.set_defaults(handler=run_candles)
    candles_verify = candle_actions.add_parser(
        "verify",
        help="Verify stored candle files.",
        description="Verify stored candle files.",
    )
    candles_verify.add_argument("instrument", help="Instrument name.")
    candles_verify.set_defaults(handler=run_candles)
    candles_delete = candle_actions.add_parser(
        "delete",
        help="Delete stored candles of an instrument.",
        description="Delete stored candles of an instrument.",
    )
    candles_delete.add_argument("instrument", help="Instrument name.")
    candles_delete.set_defaults(handler=run_candles)
    search = commands.add_parser(
        "search",
        help="Plan and run the automatic search.",
        description="Show search rounds and combinations, and run searches.",
    )
    search.set_defaults(handler=run_search)
    search_actions = search.add_subparsers(
        dest="search_command", required=True, metavar="command"
    )
    search_plan = search_actions.add_parser(
        "plan",
        help="Show rounds and combinations without running.",
        description="Show rounds, options and combinations without running.",
    )
    search_plan.add_argument("strategy", help="Strategy name.")
    search_plan.add_argument("instrument", help="Instrument name.")
    search_plan.set_defaults(handler=run_search)
    worker = commands.add_parser(
        "worker",
        help="Run the job queue until it is empty.",
        description="Run queued tasks on this device, one worker per device.",
    )
    worker.set_defaults(handler=run_worker_command)
    return parser


def _usage_error(message: str) -> SlabError:
    return SlabError(
        "usage_error",
        f"Invalid command or arguments: {message}.",
        "Run 'slab --help' for available commands.",
    )


def _internal_error(exc: Exception) -> SlabError:
    detail = str(exc) or type(exc).__name__
    return SlabError(
        "internal_error",
        f"Unexpected internal error: {detail}.",
        "Report this problem with the command you ran.",
    )


def _emit_error(error: SlabError) -> int:
    _write_json(sys.stderr, error.to_dict())
    return 2 if error.code == "usage_error" else 1


def _write_json(stream: TextIO, payload: dict[str, Any]) -> None:
    stream.write(json.dumps(payload, ensure_ascii=True) + "\n")
