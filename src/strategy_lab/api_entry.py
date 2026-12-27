import sys
from argparse import Namespace
from pathlib import Path
from typing import Any


def run_api_command(args: Namespace, root: Path) -> dict[str, Any] | None:
    if getattr(args, "api_command", None) == "startup":
        from strategy_lab.api.startup import run_startup

        return run_startup(root, args.startup_command)
    from strategy_lab.api.server import run_api

    run_api(root)
    return None


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        return 2
    from strategy_lab.api.server import run_logged_api

    return run_logged_api(Path(args[0]))


if __name__ == "__main__":
    raise SystemExit(main())
