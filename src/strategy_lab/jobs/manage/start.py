from collections.abc import Mapping
from pathlib import Path
from typing import Any

from strategy_lab.config.lock import config_lock
from strategy_lab.config.search_request import search_configuration
from strategy_lab.jobs.manage.common import data_path_for
from strategy_lab.jobs.prepare.configuration import configuration_snapshot
from strategy_lab.mining.planning.plan import plan_from_configuration
from strategy_lab.storage.queue.tasks import create_task


def start_search(
    root: Path,
    strategy: str,
    instrument: str,
    changes: Mapping[str, Any] | None = None,
    run_requested: bool = False,
) -> dict[str, Any]:
    with config_lock(root):
        loaded = search_configuration(root, strategy, instrument, changes, locked=True)
        plan = plan_from_configuration(loaded, strategy, instrument)
        snapshot = configuration_snapshot(
            loaded["strategy"].model,
            loaded["search"].model,
            loaded["instrument"].model,
        )
        data_path = data_path_for(root, create=True)
        request = {
            "strategy": strategy,
            "instrument": instrument,
            "changes": dict(changes) if changes is not None else {},
        }
        task = create_task(
            data_path,
            "search",
            strategy,
            instrument,
            total_rounds=plan.total_rounds,
            request=request,
            click_configuration=snapshot,
            run_requested=run_requested,
        )
    return {
        "status": "ok",
        "id": task.id,
        "strategy": task.strategy,
        "instrument": task.instrument,
        "state": task.state,
        "total_rounds": task.total_rounds,
        "warnings": [
            {"code": warning.code, "message": warning.message}
            for warning in plan.warnings
        ],
        "run": "slab worker",
        "message": "Task queued; run 'slab worker' to execute it.",
    }
