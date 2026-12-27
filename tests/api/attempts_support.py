from pathlib import Path
import sys

JOBS_TESTS = Path(__file__).resolve().parents[1] / "jobs"
if str(JOBS_TESTS) not in sys.path:
    sys.path.insert(0, str(JOBS_TESTS))

from manage_support import sample_summary

from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import create_task

NONE = type(None)
ATTEMPT_FIELDS = {
    "id": (int,),
    "strategy": (str,),
    "instrument": (str,),
    "attempt_date": (str,),
    "task_id": (int,),
    "round_number": (int,),
    "type": (str,),
    "tests": (int,),
    "regions_evaluated": (int,),
    "tests_without_acceptable_region": (int,),
    "sharpe_count": (int,),
    "sharpe_mean": (int, float, NONE),
    "sharpe_variance": (int, float, NONE),
    "sharpe_best": (int, float, NONE),
}
TOTALS_FIELDS = {
    "tests": (int,),
    "regions_evaluated": (int,),
    "tests_without_acceptable_region": (int,),
    "sharpe_count": (int,),
}
ATTEMPTS_FIELDS = {
    "attempts": (list,),
    "total": (int,),
    "total_pages": (int,),
    "page": (int,),
    "page_size": (int,),
    "strategy": (str, NONE),
    "instrument": (str, NONE),
    "totals": (dict,),
}
DELETED_FIELDS = {
    "deleted": (int,),
    "effect": (str,),
}


def seed_attempt(
    data_path: Path,
    index: int,
    *,
    strategy: str = "channel_breakout",
    instrument: str = "alpha",
    tests: int = 10,
) -> int:
    task = create_task(
        data_path,
        "search",
        strategy,
        instrument,
        configuration={"probe": index},
        total_rounds=1,
    )
    start_round(data_path, task.id, 1, f"round-{task.id}")
    record_round_result(
        data_path,
        task.id,
        1,
        sample_summary(f"round-{task.id}", tests=tests, find_count=index),
        attempt_date="2026-01-02",
    )
    return task.id


def seed_standard_attempts(data_path: Path) -> None:
    seed_attempt(data_path, 1, strategy="s1", instrument="alpha", tests=10)
    seed_attempt(data_path, 2, strategy="s1", instrument="alpha", tests=20)
    seed_attempt(data_path, 3, strategy="s2", instrument="alpha", tests=30)
    seed_attempt(data_path, 4, strategy="s2", instrument="beta", tests=40)
    seed_attempt(data_path, 5, strategy="s1", instrument="beta", tests=50)
    with open_database(data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                "UPDATE attempts SET sharpe_mean = NULL, sharpe_variance = NULL, "
                "sharpe_best = NULL WHERE id = 5"
            )
            transaction.execute(
                "UPDATE attempts SET sharpe_mean = ? WHERE id = 1",
                (0.123456789012345,),
            )


def assert_attempts_types(payload):
    assert set(payload) == set(ATTEMPTS_FIELDS)
    for name, allowed in ATTEMPTS_FIELDS.items():
        assert type(payload[name]) in allowed, (name, payload[name])
    assert set(payload["totals"]) == set(TOTALS_FIELDS)
    for name, allowed in TOTALS_FIELDS.items():
        assert type(payload["totals"][name]) in allowed, (name, payload[name])
    for item in payload["attempts"]:
        assert set(item) == set(ATTEMPT_FIELDS)
        for name, allowed in ATTEMPT_FIELDS.items():
            assert type(item[name]) in allowed, (name, item[name])
