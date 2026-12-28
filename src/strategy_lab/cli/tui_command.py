import sys
from argparse import Namespace
from pathlib import Path

from strategy_lab.errors import SlabError


def run_tui_command(args: Namespace, root: Path) -> None:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SlabError(
            "usage_error",
            "The panel needs an interactive terminal.",
            "Run 'slab tui' directly in a terminal, without pipes or redirection.",
        )
    from strategy_lab.tui.app import run_tui

    run_tui(root)
