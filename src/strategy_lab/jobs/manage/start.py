from pathlib import Path
from typing import Any

from strategy_lab.jobs.manage.common import data_path_for
from strategy_lab.mining.planning.plan import search_plan
from strategy_lab.storage.queue.tasks import create_task


def start_search(root: Path, strategy: str, instrument: str) -> dict[str, Any]:
    plan = search_plan(root, strategy, instrument)
    data_path = data_path_for(root, create=True)
    task = create_task(
        data_path,
        "search",
        strategy,
        instrument,
        total_rounds=plan.total_rounds,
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
