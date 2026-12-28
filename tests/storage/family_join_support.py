from strategy_lab.storage.queue.tasks import create_task, update_task

ROUND_KEY = "M1:long:points:stop_multiple:opposite_signal"


def make_summary(round_key=ROUND_KEY):
    return {
        "round_key": round_key,
        "end_reason": "limit",
        "tests": 10,
        "discarded_tests": 0,
        "tests_with_good_region": 1,
        "good_region_count": 1,
        "stored_region_count": 1,
        "lines": 1,
        "lines_to_scan": 1,
        "elapsed_seconds": 0.0,
        "last_find_test": None,
        "regions_evaluated": 1,
        "tests_without_acceptable_region": 0,
        "sharpe_count": 0,
        "sharpe_mean": None,
        "sharpe_variance": None,
        "sharpe_best": None,
        "find_count": 0,
    }


def prepared_task(data_path):
    task = create_task(
        data_path,
        "search",
        "channel_breakout",
        "alpha",
        total_rounds=1,
    )
    updated = update_task(
        data_path,
        task.id,
        configuration={"search": {"family_min_equal_trades": 0.7}},
    )
    assert updated is not None
    return task
