from argparse import Namespace
from pathlib import Path


def run_api_command(args: Namespace, root: Path) -> None:
    from strategy_lab.api.server import run_api

    run_api(root)
