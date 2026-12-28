from queue_support import INSTRUMENT, STRATEGY_NAME, make_project
from watcher_support import (
    FakeClock,
    FakeOpener,
    alive_factory,
    fail_last,
    make_watcher,
)

from strategy_lab.storage.queue.family_joins import (
    claim_join,
    mark_join_ready,
    requeue_family_joins,
)
from strategy_lab.storage.queue.tasks import change_state, create_task, update_task


def add_queued_join(project, timeframe="M1"):
    task = create_task(project.data_path, "search", STRATEGY_NAME, INSTRUMENT)
    assert change_state(project.data_path, task.id, "queued", "running")
    assert change_state(project.data_path, task.id, "running", "done")
    update_task(project.data_path, task.id, family_timeframes=(timeframe,))
    assert (
        requeue_family_joins(
            project.data_path,
            task.id,
            [timeframe],
            min_equal_trades=0.7,
        )
        == "queued"
    )
    return task


def test_watcher_opens_worker_when_only_join_is_queued(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    add_queued_join(project)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    assert len(opener.calls) == 1
    assert watcher.state()["state"] == "starting"


def test_join_moving_from_queued_confirms_own_worker(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    task = add_queued_join(project)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    assert watcher.state()["state"] == "starting"
    claimed = claim_join(project.data_path, task.id, "M1")
    assert claimed is not None
    state = watcher.check_and_state()
    assert state["state"] == "running"
    assert state["started_at"] is not None
    assert state["last_error"] is None
    assert mark_join_ready(
        project.data_path,
        task.id,
        "M1",
        line_count=2,
        family_count=1,
    )


def test_three_failed_openings_with_only_join_queued_stop_and_new_join_restarts(
    tmp_path,
):
    project = make_project(tmp_path, candles=False, marker=False)
    add_queued_join(project)
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    assert len(opener.calls) == 1
    for streak in (1, 2, 3):
        fail_last(opener, watcher)
        assert watcher.state()["state"] == "stopped"
        if streak < 3:
            watcher.check()
            assert len(opener.calls) == streak + 1
    watcher.check()
    assert len(opener.calls) == 3
    assert watcher.state()["last_error"]["code"] == "worker_start_failed"
    add_queued_join(project, "M5")
    watcher.check()
    assert len(opener.calls) == 4
    assert watcher.state()["last_error"] is None


def test_join_waiting_or_ready_does_not_open_worker(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    task = add_queued_join(project)
    claimed = claim_join(project.data_path, task.id, "M1")
    assert claimed is not None
    assert mark_join_ready(
        project.data_path,
        task.id,
        "M1",
        line_count=2,
        family_count=1,
    )
    clock = FakeClock()
    opener = FakeOpener(alive_factory)
    watcher = make_watcher(project, opener, clock)
    watcher.check()
    assert opener.calls == []
