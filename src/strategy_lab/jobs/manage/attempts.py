from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.common import existing_data_path
from strategy_lab.storage.queue.attempts import (
    delete_attempts_selected,
    list_attempts,
)
from strategy_lab.storage.queue.models import Attempt

ATTEMPT_DELETE_EFFECT = (
    "Later statistics will underestimate how many attempts were made."
)
TOTAL_FIELDS = (
    "tests",
    "regions_evaluated",
    "tests_without_acceptable_region",
    "sharpe_count",
)


def _check_paging(page: int, page_size: int) -> None:
    if int(page) < 1 or int(page_size) < 1:
        raise SlabError(
            "usage_error",
            "Page and page size must be one or more.",
            "Pass --page and --page-size with integers of one or more.",
        )


def _matching(
    attempts: list[Attempt],
    strategy: str | None,
    instrument: str | None,
) -> list[Attempt]:
    return [
        item
        for item in attempts
        if (strategy is None or item.strategy == strategy)
        and (instrument is None or item.instrument == instrument)
    ]


def _attempt_dict(item: Attempt) -> dict[str, Any]:
    return {
        "id": item.id,
        "strategy": item.strategy,
        "instrument": item.instrument,
        "attempt_date": item.attempt_date,
        "task_id": item.task_id,
        "round_number": item.round_number,
        "type": item.type,
        "tests": item.tests,
        "regions_evaluated": item.regions_evaluated,
        "tests_without_acceptable_region": item.tests_without_acceptable_region,
        "sharpe_count": item.sharpe_count,
        "sharpe_mean": item.sharpe_mean,
        "sharpe_variance": item.sharpe_variance,
        "sharpe_best": item.sharpe_best,
    }


def _totals(items: list[Attempt]) -> dict[str, int]:
    return {name: sum(getattr(item, name) for item in items) for name in TOTAL_FIELDS}


def list_attempts_command(
    root: Path,
    *,
    strategy: str | None = None,
    instrument: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    _check_paging(page, page_size)
    data_path = existing_data_path(root)
    rows = [] if data_path is None else list_attempts(data_path)
    matched = _matching(rows, strategy, instrument)
    total = len(matched)
    total_pages = (total + int(page_size) - 1) // int(page_size) if total else 0
    offset = (int(page) - 1) * int(page_size)
    page_rows = matched[offset : offset + int(page_size)]
    return {
        "attempts": [_attempt_dict(item) for item in page_rows],
        "total": total,
        "total_pages": total_pages,
        "page": int(page),
        "page_size": int(page_size),
        "strategy": strategy,
        "instrument": instrument,
        "totals": _totals(matched),
    }


def delete_attempts_command(
    root: Path,
    *,
    attempt_id: int | None = None,
    strategy: str | None = None,
    instrument: str | None = None,
    yes: bool = False,
) -> dict[str, Any]:
    if attempt_id is None and strategy is None and instrument is None:
        raise SlabError(
            "usage_error",
            "An attempt selection is required; refusing to delete every attempt.",
            "Pass --id, --strategy or --instrument to select the attempts to delete.",
        )
    data_path = existing_data_path(root)
    rows = [] if data_path is None else list_attempts(data_path)
    if attempt_id is not None:
        rows = [item for item in rows if item.id == int(attempt_id)]
    matched = _matching(rows, strategy, instrument)
    count = len(matched)
    if not yes:
        raise SlabError(
            "confirmation_required",
            f"{count} attempt rows would be deleted.",
            "Run the same command with --yes to delete them.",
            details={"count": count, "effect": ATTEMPT_DELETE_EFFECT},
        )
    deleted = 0
    if data_path is not None:
        deleted = delete_attempts_selected(
            data_path,
            attempt_id=attempt_id,
            strategy=strategy,
            instrument=instrument,
        )
    return {
        "status": "ok",
        "deleted": deleted,
        "effect": ATTEMPT_DELETE_EFFECT,
    }
