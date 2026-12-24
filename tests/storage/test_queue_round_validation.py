import pytest

from strategy_lab.errors import SlabError
from strategy_lab.storage.database import open_database
from strategy_lab.storage.queue.attempts import list_attempts
from strategy_lab.storage.queue.rounds import (
    list_rounds,
    record_round_result,
    start_round,
    update_round_progress,
)
from strategy_lab.storage.queue.tasks import create_task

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


def make_task(tmp_path):
    return create_task(tmp_path, "search", "alpha_strategy", "alpha")


def test_attempt_date_is_mandatory_valid_and_not_derived(tmp_path):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t0")
    with pytest.raises(TypeError):
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(),
            finished_at="2026-12-23T10:05:00+00:00",
        )
    for value in (
        "",
        "2026-2-3",
        "2026-02-30",
        "23/12/2026",
        "2026-12-23T00:00:00",
        "20261223",
        None,
    ):
        with pytest.raises(ValueError) as exc_info:
            record_round_result(
                tmp_path,
                task.id,
                1,
                make_summary(),
                attempt_date=value,
                finished_at="2026-12-23T10:05:00+00:00",
            )
        assert "attempt_date" in str(exc_info.value)
    assert list_rounds(tmp_path, task.id)[0].state == "running"
    assert list_attempts(tmp_path) == []
    recorded = record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-12-24",
        finished_at="2026-12-23T23:30:00+00:00",
    )
    assert recorded.state == "done"
    assert list_attempts(tmp_path)[0].attempt_date == "2026-12-24"


def test_summary_validation_rejects_bad_values_before_writing(tmp_path):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t0")
    required = (
        "round_key",
        "end_reason",
        "tests",
        "discarded_tests",
        "tests_with_good_region",
        "good_region_count",
        "stored_region_count",
        "lines",
        "lines_to_scan",
        "elapsed_seconds",
        "regions_evaluated",
        "tests_without_acceptable_region",
        "sharpe_count",
    )
    for column in required:
        summary = make_summary()
        summary[column] = None
        with pytest.raises(ValueError) as exc_info:
            record_round_result(
                tmp_path, task.id, 1, summary, attempt_date="2026-12-23"
            )
        assert column in str(exc_info.value)
        summary = make_summary()
        del summary[column]
        with pytest.raises(ValueError) as exc_info:
            record_round_result(
                tmp_path, task.id, 1, summary, attempt_date="2026-12-23"
            )
        assert column in str(exc_info.value)
    integer_columns = (
        "tests",
        "discarded_tests",
        "tests_with_good_region",
        "good_region_count",
        "stored_region_count",
        "lines",
        "lines_to_scan",
        "last_find_test",
        "regions_evaluated",
        "tests_without_acceptable_region",
        "sharpe_count",
        "find_count",
    )
    for column in integer_columns:
        for bad in (1.5, "3", True, -1, float("nan"), float("inf")):
            summary = make_summary()
            summary[column] = bad
            with pytest.raises(ValueError) as exc_info:
                record_round_result(
                    tmp_path, task.id, 1, summary, attempt_date="2026-12-23"
                )
            assert column in str(exc_info.value)
    for column in (
        "elapsed_seconds",
        "sharpe_mean",
        "sharpe_variance",
        "sharpe_best",
    ):
        for bad in (
            float("nan"),
            float("inf"),
            float("-inf"),
            "1.5",
            True,
        ):
            summary = make_summary()
            summary[column] = bad
            with pytest.raises(ValueError) as exc_info:
                record_round_result(
                    tmp_path, task.id, 1, summary, attempt_date="2026-12-23"
                )
            assert column in str(exc_info.value)
    for column in ("sharpe_mean", "sharpe_variance", "sharpe_best"):
        summary = make_summary()
        summary[column] = None
        with pytest.raises(ValueError) as exc_info:
            record_round_result(
                tmp_path, task.id, 1, summary, attempt_date="2026-12-23"
            )
        assert column in str(exc_info.value)
    with pytest.raises(ValueError) as exc_info:
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(find_count=None),
            attempt_date="2026-12-23",
        )
    assert "find_count" in str(exc_info.value)
    assert list_rounds(tmp_path, task.id)[0].state == "running"
    assert list_rounds(tmp_path, task.id)[0].summary is None
    assert list_attempts(tmp_path) == []


def test_record_round_result_requires_running_round_and_matching_key(tmp_path):
    task = make_task(tmp_path)
    with pytest.raises(ValueError):
        record_round_result(
            tmp_path, task.id, 1, make_summary(), attempt_date="2026-12-23"
        )
    start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t0")
    with pytest.raises(ValueError) as exc_info:
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(round_key="other"),
            attempt_date="2026-12-23",
        )
    assert "round_key" in str(exc_info.value)
    assert update_round_progress(tmp_path, task.id, 1, tests=10, find_count=1)
    with pytest.raises(ValueError) as exc_info:
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(round_key="other"),
            attempt_date="2026-12-23",
        )
    assert "round_key" in str(exc_info.value)
    rounds = list_rounds(tmp_path, task.id)
    assert rounds[0].state == "running"
    assert rounds[0].summary["tests"] == 10
    assert rounds[0].summary["find_count"] == 1
    assert list_attempts(tmp_path) == []
    recorded = record_round_result(
        tmp_path,
        task.id,
        1,
        make_summary(),
        attempt_date="2026-12-23",
        finished_at="2026-12-23T10:05:00+00:00",
    )
    assert recorded.state == "done"
    assert recorded.started_at == "t0"


def test_start_round_restarts_unfinished_round_and_clears_everything(tmp_path):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t0")
    assert update_round_progress(tmp_path, task.id, 1, tests=50, find_count=4)
    with open_database(tmp_path) as connection:
        connection.execute(
            "UPDATE rounds SET end_reason = 'stale', discarded_tests = 1, "
            "tests_with_good_region = 1, good_region_count = 1, "
            "stored_region_count = 1, lines = 1, lines_to_scan = 1, "
            "elapsed_seconds = 1.0, last_find_test = 1, regions_evaluated = 1, "
            "tests_without_acceptable_region = 1, sharpe_count = 1, "
            "sharpe_mean = 1.0, sharpe_variance = 1.0, sharpe_best = 1.0, "
            "find_count = 4 WHERE task_id = ? AND round_number = 1",
            (task.id,),
        )
    with pytest.raises(ValueError):
        start_round(tmp_path, task.id, 1, "other", started_at="t1")
    restarted = start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t1")
    assert restarted.state == "running"
    assert restarted.started_at == "t0"
    assert restarted.finished_at is None
    assert restarted.summary is None
    assert update_round_progress(tmp_path, task.id, 1, tests=0, find_count=0)
    assert list_rounds(tmp_path, task.id)[0].summary == {
        **{
            column: None
            for column in (
                "end_reason",
                "discarded_tests",
                "tests_with_good_region",
                "good_region_count",
                "stored_region_count",
                "lines",
                "lines_to_scan",
                "elapsed_seconds",
                "last_find_test",
                "regions_evaluated",
                "tests_without_acceptable_region",
                "sharpe_count",
                "sharpe_mean",
                "sharpe_variance",
                "sharpe_best",
            )
        },
        "round_key": ROUND_KEY,
        "tests": 0,
        "find_count": 0,
    }


def test_progress_only_running_monotonic_and_summary_keeps_find_count(tmp_path):
    task = make_task(tmp_path)
    assert update_round_progress(tmp_path, task.id, 1, tests=1, find_count=0) is False
    start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t0")
    assert update_round_progress(tmp_path, task.id, 1, tests=10, find_count=2)
    assert update_round_progress(tmp_path, task.id, 1, tests=10, find_count=2)
    assert update_round_progress(tmp_path, task.id, 1, tests=20, find_count=3)
    summary = list_rounds(tmp_path, task.id)[0].summary
    assert summary["tests"] == 20
    assert summary["find_count"] == 3
    with pytest.raises(ValueError) as exc_info:
        update_round_progress(tmp_path, task.id, 1, tests=15, find_count=3)
    assert "tests" in str(exc_info.value)
    with pytest.raises(ValueError) as exc_info:
        update_round_progress(tmp_path, task.id, 1, tests=20, find_count=2)
    assert "find_count" in str(exc_info.value)
    for tests, find_count, column in (
        (1.5, 3, "tests"),
        ("20", 3, "tests"),
        (-1, 3, "tests"),
        (20, 1.5, "find_count"),
        (20, "3", "find_count"),
        (20, -1, "find_count"),
    ):
        with pytest.raises(ValueError) as exc_info:
            update_round_progress(
                tmp_path, task.id, 1, tests=tests, find_count=find_count
            )
        assert column in str(exc_info.value)
    summary = list_rounds(tmp_path, task.id)[0].summary
    assert summary["tests"] == 20
    assert summary["find_count"] == 3
    final = make_summary(tests=100)
    del final["find_count"]
    recorded = record_round_result(
        tmp_path,
        task.id,
        1,
        final,
        attempt_date="2026-12-23",
        finished_at="2026-12-23T10:05:00+00:00",
    )
    assert recorded.summary["tests"] == 100
    assert recorded.summary["find_count"] == 3
    assert update_round_progress(tmp_path, task.id, 1, tests=101, find_count=4) is False
    assert list_rounds(tmp_path, task.id)[0] == recorded


def test_final_summary_cannot_go_backwards(tmp_path):
    task = make_task(tmp_path)
    start_round(tmp_path, task.id, 1, ROUND_KEY, started_at="t0")
    update_round_progress(tmp_path, task.id, 1, tests=50, find_count=3)
    with pytest.raises(ValueError) as exc_info:
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(tests=40),
            attempt_date="2026-12-23",
        )
    assert "tests" in str(exc_info.value)
    with pytest.raises(ValueError) as exc_info:
        record_round_result(
            tmp_path,
            task.id,
            1,
            make_summary(find_count=2),
            attempt_date="2026-12-23",
        )
    assert "find_count" in str(exc_info.value)
    rounds = list_rounds(tmp_path, task.id)
    assert rounds[0].state == "running"
    assert rounds[0].summary["tests"] == 50
    assert rounds[0].summary["find_count"] == 3
    assert list_attempts(tmp_path) == []


def test_missing_task_gives_task_not_found(tmp_path):
    for call in (
        lambda: start_round(tmp_path, 999, 1, ROUND_KEY),
        lambda: record_round_result(
            tmp_path, 999, 1, make_summary(), attempt_date="2026-12-23"
        ),
        lambda: update_round_progress(tmp_path, 999, 1, tests=1, find_count=0),
    ):
        with pytest.raises(SlabError) as exc_info:
            call()
        assert exc_info.value.code == "task_not_found"
        assert exc_info.value.hint
    assert list_attempts(tmp_path) == []
