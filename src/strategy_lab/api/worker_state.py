from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.common import data_path_for
from strategy_lab.jobs.state.worker_lock import worker_lock_held


def worker_state(root: Path, watcher: Any = None) -> dict[str, Any]:
    if watcher is not None:
        return watcher.state()
    try:
        held = worker_lock_held(data_path_for(root, create=False))
    except SlabError as exc:
        if exc.code != "internal_error":
            raise
        return {
            "state": "stopped",
            "started_at": None,
            "last_error": {"code": exc.code, "message": exc.message},
        }
    return {
        "state": "running" if held else "stopped",
        "started_at": None,
        "last_error": None,
    }
