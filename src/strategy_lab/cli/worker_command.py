from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab.jobs.worker.loop import run_worker


def run_worker_command(args: Namespace, root: Path) -> dict[str, Any]:
    return run_worker(root)
