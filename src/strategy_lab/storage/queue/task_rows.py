import json
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.storage.queue.models import Task

COLUMNS = (
    "id, type, strategy, instrument, state, created_at, started_at, finished_at, "
    "pending_request, failure_code, failure_message, configuration_json, "
    "code_signature, holdout_cut, candle_signature, total_rounds, result_folder, "
    "request_json, click_configuration_json, run_requested"
)
UNSET = object()
JSON_COLUMNS = {
    11: "configuration_json",
    17: "request_json",
    18: "click_configuration_json",
}


def dump_configuration(configuration: object) -> str | None:
    if configuration is UNSET:
        return None
    return dump_json(configuration)


def dump_json(value: object) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def row_to_task(row) -> Task:
    return Task(
        id=row[0],
        type=row[1],
        strategy=row[2],
        instrument=row[3],
        state=row[4],
        created_at=row[5],
        started_at=row[6],
        finished_at=row[7],
        pending_request=row[8],
        failure_code=row[9],
        failure_message=row[10],
        configuration=_task_json(row, 11),
        code_signature=row[12],
        holdout_cut=row[13],
        candle_signature=row[14],
        total_rounds=row[15],
        result_folder=row[16],
        request=_task_json(row, 17),
        click_configuration=_task_json(row, 18),
        run_requested=bool(row[19]),
    )


def _task_json(row, index: int) -> Any:
    value = row[index]
    if value is None:
        return None
    try:
        return json.loads(value)
    except (ValueError, RecursionError):
        column = JSON_COLUMNS[index]
        raise SlabError(
            "schema_invalid",
            f"Task {row[0]} has invalid JSON in column '{column}'.",
            "Restore the database from a backup or start a new task.",
            details={"task_id": row[0]},
        ) from None
