from family_join_support import ROUND_KEY, make_summary, prepared_task

from strategy_lab.storage import database
from strategy_lab.storage.queue.family_joins import (
    claim_join,
    fail_queued_joins,
    fail_running_joins,
    list_family_joins,
    mark_join_failed,
    mark_join_ready,
    next_queued_join,
)
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import (
    change_state,
    delete_task_unless_running,
    get_task,
    update_task,
)

def test_claim_ready_and_failed_transitions(tmp_path):
    task = prepared_task(tmp_path)
    update_task(tmp_path, task.id, family_timeframes=("M1", "M5"))
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-01-10",
        join_timeframe="M1",
    )
    m5_key = "M5:long:points:stop_multiple:opposite_signal"
    start_round(tmp_path, task.id, 2, m5_key)
    record_round_result(
        tmp_path,
        task.id,
        2,
        make_summary(m5_key),
        attempt_date="2026-01-10",
        join_timeframe="M5",
    )
    queued = next_queued_join(tmp_path)
    assert queued is not None
    assert (queued.task_id, queued.timeframe, queued.state) == (task.id, "M1", "queued")
    claimed = claim_join(tmp_path, task.id, "M1")
    assert claimed is not None and claimed.state == "running"
    assert claim_join(tmp_path, task.id, "M1") is None
    remaining = next_queued_join(tmp_path)
    assert remaining is not None and remaining.timeframe == "M5"
    assert mark_join_ready(
        tmp_path,
        task.id,
        "M1",
        line_count=10,
        family_count=3,
    )
    row = list_family_joins(tmp_path, task.id)[0]
    assert (row.state, row.line_count, row.family_count) == ("ready", 10, 3)
    assert row.min_equal_trades == 0.7
    assert mark_join_failed(
        tmp_path,
        task.id,
        "M5",
        "memory_limit",
        "too much memory",
    )
    failed = [r for r in list_family_joins(tmp_path, task.id) if r.timeframe == "M5"][0]
    assert failed.state == "failed"
    assert failed.failure_code == "memory_limit"
    assert failed.failure_message == "too much memory"


def test_recovery_fails_running_and_queued_separately(tmp_path):
    task = prepared_task(tmp_path)
    update_task(tmp_path, task.id, family_timeframes=("M1", "M5"))
    for tf in ("M1", "M5"):
        start_round(
            tmp_path, task.id, 1 if tf == "M1" else 2, ROUND_KEY.replace("M1", tf, 1)
        )
        record_round_result(
            tmp_path,
            task.id,
            1 if tf == "M1" else 2,
            make_summary(ROUND_KEY.replace("M1", tf, 1)),
            attempt_date="2026-01-10",
            join_timeframe=tf,
        )
    first = next_queued_join(tmp_path)
    assert claim_join(tmp_path, first.task_id, first.timeframe) is not None
    failed = fail_running_joins(
        tmp_path,
        "worker_crashed",
        "The worker process ended while this family join was running.",
    )
    assert [(item.task_id, item.timeframe) for item in failed] == [(task.id, "M1")]
    rows = {row.timeframe: row for row in list_family_joins(tmp_path, task.id)}
    assert rows["M1"].state == "failed"
    assert rows["M1"].failure_code == "worker_crashed"
    assert rows["M5"].state == "queued"
    assert (
        fail_queued_joins(
            tmp_path,
            "worker_interrupted",
            "The worker was interrupted.",
        )
        == 1
    )
    rows = {row.timeframe: row for row in list_family_joins(tmp_path, task.id)}
    assert rows["M5"].state == "failed"
    assert rows["M5"].failure_code == "worker_interrupted"


def test_delete_removes_task_joins_and_refuses_running_join(tmp_path):
    task = prepared_task(tmp_path)
    update_task(tmp_path, task.id, family_timeframes=("M1",))
    assert change_state(tmp_path, task.id, "queued", "running")
    assert change_state(tmp_path, task.id, "running", "done")
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-01-10",
        join_timeframe="M1",
    )
    assert claim_join(tmp_path, task.id, "M1") is not None
    assert delete_task_unless_running(tmp_path, task.id) == "join_running"
    assert get_task(tmp_path, task.id) is not None
    failed = fail_running_joins(tmp_path, "worker_crashed", "worker died")
    assert failed
    assert delete_task_unless_running(tmp_path, task.id) == "deleted"
    assert get_task(tmp_path, task.id) is None
    with database.open_database(tmp_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM family_joins").fetchone() == (
            0,
        )
