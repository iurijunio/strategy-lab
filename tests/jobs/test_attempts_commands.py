from job_support import make_project
from manage_support import error_code, sample_summary

from strategy_lab.jobs.manage.attempts import (
    delete_attempts_command,
    list_attempts_command,
)
from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.attempts import list_attempts
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import create_task


def seed_attempt(
    data_path, index, *, strategy="channel_breakout", instrument="alpha", tests=10
):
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
    return task


def test_attempts_list_pages_filters_and_totals(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    seed_attempt(project.data_path, 1, strategy="s1", instrument="alpha", tests=10)
    seed_attempt(project.data_path, 2, strategy="s1", instrument="alpha", tests=20)
    seed_attempt(project.data_path, 3, strategy="s2", instrument="alpha", tests=30)
    seed_attempt(project.data_path, 4, strategy="s2", instrument="beta", tests=40)
    seed_attempt(project.data_path, 5, strategy="s1", instrument="beta", tests=50)
    page1 = list_attempts_command(project.root, page=1, page_size=2)
    page2 = list_attempts_command(project.root, page=2, page_size=2)
    page3 = list_attempts_command(project.root, page=3, page_size=2)
    assert page1["total"] == 5
    assert page1["total_pages"] == 3
    assert [item["tests"] for item in page1["attempts"]] == [10, 20]
    assert [item["tests"] for item in page2["attempts"]] == [30, 40]
    assert [item["tests"] for item in page3["attempts"]] == [50]
    assert page1["totals"] == {
        "tests": 150,
        "regions_evaluated": 150,
        "tests_without_acceptable_region": 5,
        "sharpe_count": 25,
    }
    filtered = list_attempts_command(
        project.root, strategy="s1", instrument="alpha", page=1, page_size=10
    )
    assert [item["tests"] for item in filtered["attempts"]] == [10, 20]
    assert filtered["total"] == 2
    assert filtered["totals"]["tests"] == 30
    with open_database(project.data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute("UPDATE attempts SET tests = 111 WHERE id = 1")
    changed = list_attempts_command(project.root, strategy="s1", page=1, page_size=10)
    assert changed["attempts"][0]["tests"] == 111
    assert changed["totals"]["tests"] == 181
    empty = list_attempts_command(project.root, strategy="none")
    assert empty["attempts"] == []
    assert empty["total"] == 0


def test_attempts_delete_needs_selection_and_confirmation(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    seed_attempt(project.data_path, 1, strategy="s1", instrument="alpha", tests=10)
    seed_attempt(project.data_path, 2, strategy="s2", instrument="alpha", tests=20)
    error = error_code(delete_attempts_command, project.root)
    assert error.code == "usage_error"
    error = error_code(delete_attempts_command, project.root, strategy="s1")
    assert error.code == "confirmation_required"
    assert error.details["count"] == 1
    assert "underestimate" in error.details["effect"]
    assert len(list_attempts(project.data_path)) == 2
    deleted = delete_attempts_command(project.root, strategy="s1", yes=True)
    assert deleted["deleted"] == 1
    assert [item.strategy for item in list_attempts(project.data_path)] == ["s2"]
    remaining = list_attempts(project.data_path)[0]
    deleted = delete_attempts_command(project.root, attempt_id=remaining.id, yes=True)
    assert deleted["deleted"] == 1
    assert list_attempts(project.data_path) == []
    fresh = make_project(tmp_path, candles=False, marker=False, name="fresh")
    answer = delete_attempts_command(fresh.root, instrument="alpha", yes=True)
    assert answer["deleted"] == 0
    assert not (fresh.data_path / "slab.db").exists()
