import json
import sys
from argparse import ArgumentParser, Namespace
from collections.abc import Callable, Sequence
from importlib import import_module
from pathlib import Path
from typing import Any, TextIO

from strategy_lab.api_entry import run_api_command
from strategy_lab.cli.config_commands import run_config
from strategy_lab.cli.parser import _UsageError, build_parser
from strategy_lab.cli.tui_command import run_tui_command
from strategy_lab.config.paths import project_root
from strategy_lab.errors import SlabError

Command = Callable[[Namespace, Path], dict[str, Any] | None]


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
    if payload is None:
        return 0
    _write_json(sys.stdout, payload)
    return 0


def _build_parser() -> ArgumentParser:
    return build_parser(
        {
            "config": run_config,
            "doctor": _late("doctor_command", "run_doctor"),
            "candles": _late("candles_command", "run_candles"),
            "search": _late("search_command", "run_search"),
            "jobs": _late("jobs_command", "run_jobs"),
            "attempts": _late("attempts_command", "run_attempts"),
            "worker": _late("worker_command", "run_worker_command"),
            "api": run_api_command,
            "tui": run_tui_command,
        }
    )


def _late(module: str, name: str) -> Command:
    def run(args: Namespace, root: Path) -> dict[str, Any] | None:
        command = getattr(import_module(f"strategy_lab.cli.{module}"), name)
        return command(args, root)

    return run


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
