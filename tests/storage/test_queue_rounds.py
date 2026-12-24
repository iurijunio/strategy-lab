import sqlite3

import pytest

from strategy_lab.storage.database import open_database
from strategy_lab.storage.queue.attempts import delete_attempts, list_attempts
from strategy_lab.storage.queue.rounds import (
    list_rounds,
    record_round_result,
    start_round,
)
from strategy_lab.storage.queue.tasks import create_task, delete_task

ROUND_KEY = "M1:long:points:stop_multiple:opposite_signal"


def make_summary(**overrides):
    values = {
        "round_key": ROUND_KEY,
        "end_reason": "test_limit",
        "tests": 100,
        "discarded_tests": 5,
        "tests_with_good_region": 10,
        "good_region_count": 20,
        "stored_region_count": 30,
        "lines": 4,
        "lines_to_scan": 2,
        "elapsed_seconds": 12.5,
        "last_find_test": 70,
        "regions_evaluated": 444600,
        "tests_without_acceptable_region": 15,
        "sharpe_count": 85,
        "sharpe_mean": 0.5,
        "sharpe_variance": 0.25,
        "sharpe_best": 2.5,
        "find_count": 7,
    }
    values.update(overrides)
    return values


def make_task(tmp_path, task_type="search"):
    return create_task(tmp_path, task_type, "alpha_strategy", "alpha")


def test_start_and_list_rounds(tmp_path):
    task = make_task(tmp_path)
    first = start_round(
        tmp_path, task.id, 1, ROUND_KEY, started_at="2026-12-23T10:00:00+00:00"
    )
    second = start_round(tmp_path, task.id, 2, "M1:short:points:stop_multiple:reverse")
    assert first.state == "running"
    assert first.round_number == 1
    assert first.round_key == ROUND_KEY
    assert first.started_at == "2026-12-23T10:00:00+00:00"
    assert first.summary is None
    rounds = list_rounds(tmp_path, task.id)
    assert [item.round_number for item in rounds] == [1, 2]
    assert second.round_number == 2
    assert second.started_at is not None
    assert list_rounds(tmp_path, 999) == []


def test_record_round_result_stores_summary_and_attempt(tmp_path):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t0")
    summary = make_summary()
    result = record_round_result(
        tmp_path,
        task.id,
        1,
        summary,
        attempt_date="2026-12-23",
        finished_at="2026-12-23T10:05:00+00:00",
    )
    assert result.state == "done"
    assert result.started_at == "t0"
    assert result.finished_at == "2026-12-23T10:05:00+00:00"
    assert result.summary == summary
    rounds = list_rounds(tmp_path, task.id)
    assert rounds == [result]
    attempts = list_attempts(tmp_path)
    assert len(attempts) == 1
    attempt = attempts[0]
    assert attempt.strategy == "alpha_strategy"
    assert attempt.instrument == "alpha"
    assert attempt.attempt_date == "2026-12-23"
    assert attempt.task_id == task.id
    assert attempt.round_number == 1
    assert attempt.type == "search"
    assert attempt.tests == 100
    assert attempt.regions_evaluated == 444600
    assert attempt.tests_without_acceptable_region == 15
    assert attempt.sharpe_count == 85
    assert attempt.sharpe_mean == 0.5
    assert attempt.sharpe_variance == 0.25
    assert attempt.sharpe_best == 2.5


def test_null_sharpe_values_are_stored_when_count_is_zero(tmp_path):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    summary = make_summary(
        sharpe_count=0,
        sharpe_mean=None,
        sharpe_variance=None,
        sharpe_best=None,
        tests_without_acceptable_region=100,
    )
    recorded = record_round_result(
        tmp_path,
        task.id,
        1,
        summary,
        attempt_date="2026-12-23",
        finished_at="2026-12-23T10:05:00+00:00",
    )
    assert recorded.summary["sharpe_count"] == 0
    assert recorded.summary["sharpe_mean"] is None
    assert recorded.summary["sharpe_variance"] is None
    assert recorded.summary["sharpe_best"] is None
    attempt = list_attempts(tmp_path)[0]
    assert attempt.sharpe_count == 0
    assert attempt.sharpe_mean is None
    assert attempt.sharpe_variance is None
    assert attempt.sharpe_best is None
    assert attempt.tests_without_acceptable_region == 100


def test_finished_round_is_not_rewritten_and_deleted_attempt_does_not_come_back(
    tmp_path,
):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    first = record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-12-23",
        finished_at="2026-12-23T10:05:00+00:00",
    )
    with pytest.raises(ValueError):
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(tests=120),
            attempt_date="2026-12-23",
            finished_at="2026-12-23T10:06:00+00:00",
        )
    with pytest.raises(ValueError):
        start_round(
            tmp_path,
            task.id,
            1,
            ROUND_KEY,
            started_at="2026-12-23T11:00:00+00:00",
        )
    rounds = list_rounds(tmp_path, task.id)
    assert rounds == [first]
    attempts = list_attempts(tmp_path)
    assert len(attempts) == 1
    assert attempts[0].tests == 100
    assert delete_attempts(tmp_path) == 1
    with pytest.raises(ValueError):
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(),
            attempt_date="2026-12-23",
            finished_at="2026-12-23T10:07:00+00:00",
        )
    assert list_attempts(tmp_path) == []
    assert list_rounds(tmp_path, task.id) == [first]


def test_round_result_and_attempt_are_one_transaction(tmp_path):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t0")
    with open_database(tmp_path) as connection:
        connection.execute(
            "CREATE TRIGGER fail_attempt BEFORE INSERT ON attempts "
            "BEGIN SELECT RAISE(ABORT, 'boom'); END"
        )
    with pytest.raises(sqlite3.DatabaseError):
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(),
            attempt_date="2026-12-23",
            finished_at="2026-12-23T10:05:00+00:00",
        )
    rounds = list_rounds(tmp_path, task.id)
    assert rounds[0].state == "running"
    assert rounds[0].finished_at is None
    assert rounds[0].summary is None
    assert list_attempts(tmp_path) == []


def test_existing_attempt_makes_round_result_fail_and_roll_back(tmp_path):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t0")
    with open_database(tmp_path) as connection:
        connection.execute(
            "INSERT INTO attempts ("
            "strategy, instrument, attempt_date, task_id, round_number, type, tests, "
            "regions_evaluated, tests_without_acceptable_region, sharpe_count"
            ") VALUES ('alpha_strategy', 'alpha', '2026-12-23', ?, 1, 'search', "
            "50, 1, 1, 0)",
            (task.id,),
        )
    with pytest.raises(sqlite3.IntegrityError):
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(),
            attempt_date="2026-12-23",
            finished_at="2026-12-23T10:05:00+00:00",
        )
    rounds = list_rounds(tmp_path, task.id)
    assert rounds[0].state == "running"
    assert rounds[0].finished_at is None
    assert rounds[0].summary is None
    attempts = list_attempts(tmp_path)
    assert len(attempts) == 1
    assert attempts[0].tests == 50


def test_restarting_running_round_clears_finished_at_and_summary(tmp_path):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t0")
    with open_database(tmp_path) as connection:
        connection.execute(
            "UPDATE rounds SET finished_at = 'stale', tests = 5, find_count = 3 "
            "WHERE task_id = ? AND round_number = 1",
            (task.id,),
        )
    restarted = start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t1")
    assert restarted.state == "running"
    assert restarted.started_at == "t0"
    assert restarted.finished_at is None
    assert restarted.summary is None


def test_attempts_survive_task_deletion(tmp_path):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY)
    record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-12-23",
        finished_at="2026-12-23T10:05:00+00:00",
    )
    assert delete_task(tmp_path, task.id) is True
    assert list_rounds(tmp_path, task.id) == []
    attempts = list_attempts(tmp_path)
    assert len(attempts) == 1
    assert attempts[0].task_id == task.id
    assert attempts[0].strategy == "alpha_strategy"
    assert attempts[0].tests == 100


def test_list_attempts_in_arrival_order_and_delete(tmp_path):
    tasks = [make_task(tmp_path) for _ in range(3)]
    for index, task in enumerate(tasks):
        start_round(tmp_path, task.id, 1, ROUND_KEY)
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(tests=10 + index),
            attempt_date="2026-12-23",
            finished_at=f"2026-12-23T10:0{index}:00+00:00",
        )
    attempts = list_attempts(tmp_path)
    assert [item.tests for item in attempts] == [10, 11, 12]
    assert [item.id for item in attempts] == sorted(item.id for item in attempts)
    assert delete_attempts(tmp_path, attempt_id=attempts[1].id) == 1
    remaining = list_attempts(tmp_path)
    assert [item.tests for item in remaining] == [10, 12]
    assert delete_attempts(tmp_path) == 2
    assert list_attempts(tmp_path) == []
