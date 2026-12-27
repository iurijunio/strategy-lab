from manage_support import sample_summary
from queue_support import INSTRUMENT, STRATEGY_NAME

from strategy_lab.storage.queue.rounds import (
    record_round_result,
    start_round,
    update_round_progress,
)
from strategy_lab.storage.queue.tasks import change_state, create_task, update_task

NONE = type(None)
WORKER_FIELDS = {
    "state": (str,),
    "started_at": (str, NONE),
    "last_error": (dict, NONE),
}
LAST_ERROR_FIELDS = {"code": (str,), "message": (str,)}
JOB_ITEM_FIELDS = {
    "id": (int,),
    "type": (str,),
    "strategy": (str,),
    "instrument": (str,),
    "timeframes": (list, NONE),
    "state": (str,),
    "pending_request": (str, NONE),
    "run_requested": (bool,),
    "created_at": (str,),
    "started_at": (str, NONE),
    "finished_at": (str, NONE),
    "failure_code": (str, NONE),
    "failure_message": (str, NONE),
    "total_rounds": (int, NONE),
    "rounds_done": (int,),
    "current_round": (int, NONE),
    "current_tests": (int, NONE),
    "max_tests_per_round": (int, NONE),
    "find_count": (int, NONE),
    "elapsed_seconds": (int, float),
}
ROUND_FIELDS = {
    "round_number": (int,),
    "round_key": (str,),
    "state": (str,),
    "started_at": (str, NONE),
    "finished_at": (str, NONE),
    "tests": (int, NONE),
    "find_count": (int, NONE),
    "end_reason": (str, NONE),
    "elapsed_seconds": (int, float, NONE),
    "summary": (dict, NONE),
}
FAMILY_FIELDS = {
    "timeframe": (str,),
    "state": (str,),
    "count": (int, NONE),
    "min_equal_trades": (int, float, NONE),
    "failure_code": (str, NONE),
    "failure_message": (str, NONE),
}
ACTION_FIELDS = {
    "id": (int,),
    "state": (str,),
    "pending": (bool,),
    "pending_request": (str, NONE),
}
RESUME_FIELDS = {**ACTION_FIELDS, "worker": (dict,)}
DELETE_FIELDS = {
    "id": (int,),
    "deleted": (bool,),
    "folder_removed": (bool,),
    "attempts_kept": (bool,),
}


def assert_types(payload, spec):
    assert set(payload) == set(spec)
    for name, allowed in spec.items():
        assert type(payload[name]) in allowed, (name, payload[name])


def assert_worker(payload):
    assert_types(payload, WORKER_FIELDS)
    if payload["last_error"] is not None:
        assert_types(payload["last_error"], LAST_ERROR_FIELDS)


def assert_item_fields(payload, extra=()):
    assert set(payload) == set(JOB_ITEM_FIELDS) | set(extra)
    for name, allowed in JOB_ITEM_FIELDS.items():
        assert type(payload[name]) in allowed, (name, payload[name])
    if payload["timeframes"] is not None:
        assert all(type(item) is str for item in payload["timeframes"])


def assert_job_item(payload):
    assert_item_fields(payload)


def assert_job_detail(payload):
    assert_item_fields(payload, ("request", "rounds", "families"))
    assert payload["request"] is None or type(payload["request"]) is dict
    assert type(payload["rounds"]) is list
    assert type(payload["families"]) is list
    for round_item in payload["rounds"]:
        assert_types(round_item, ROUND_FIELDS)
    for family in payload["families"]:
        assert_types(family, FAMILY_FIELDS)


def setup_tasks(project):
    data_path = project.data_path
    request = {
        "strategy": STRATEGY_NAME,
        "instrument": INSTRUMENT,
        "changes": {"instruments/alpha": {"timeframes": ["M5", "M1"]}},
    }
    click = {
        "instrument": {"timeframes": ["M5", "M1"]},
        "search": {"max_tests_per_round": 123},
    }
    running = create_task(
        data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        total_rounds=2,
        result_folder=None,
        request=request,
        click_configuration=click,
        run_requested=False,
    )
    assert change_state(data_path, running.id, "queued", "running")
    start_round(data_path, running.id, 1, "M5:long:points:stop_multiple:no_signal_exit")
    assert update_round_progress(data_path, running.id, 1, tests=12, find_count=3)
    prepared = {
        "instrument": {"timeframes": ["M1"]},
        "search": {"max_tests_per_round": 77},
    }
    done = create_task(
        data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        configuration=prepared,
        total_rounds=1,
    )
    assert change_state(data_path, done.id, "queued", "running")
    key = "M1:long:points:stop_multiple:no_signal_exit"
    start_round(data_path, done.id, 1, key, started_at="2025-01-02T10:00:00+00:00")
    record_round_result(
        data_path,
        done.id,
        1,
        sample_summary(key, tests=20, find_count=5),
        attempt_date="2025-01-02",
        finished_at="2025-01-02T10:00:05+00:00",
    )
    assert change_state(data_path, done.id, "running", "done")
    to_pause = create_task(
        data_path, "search", STRATEGY_NAME, INSTRUMENT, total_rounds=1
    )
    to_resume = create_task(
        data_path, "search", STRATEGY_NAME, INSTRUMENT, total_rounds=1
    )
    to_delete = create_task(
        data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        total_rounds=1,
    )
    relative = f"searches/alpha/channel_breakout/{to_delete.id:04d}_2025-01-02"
    update_task(data_path, to_delete.id, result_folder=relative)
    folder = data_path / relative
    folder.mkdir(parents=True)
    (folder / "keep.txt").write_text("stored", encoding="utf-8")
    return {
        "running": running,
        "done": done,
        "to_pause": to_pause,
        "to_resume": to_resume,
        "to_delete": to_delete,
        "folder": folder,
    }
