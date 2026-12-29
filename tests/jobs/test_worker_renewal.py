import threading

import pytest
from job_support import INSTRUMENT, STRATEGY_NAME, make_project, make_task
from worker_support import wait_for

from strategy_lab.api.queue_watcher import QueueWatcher
from strategy_lab.jobs.state import worker_process
from strategy_lab.jobs.state.worker_process import WORKER_RENEW_ENV, start_worker
from strategy_lab.jobs.state.worker_lock import worker_lock_held, worker_session
from strategy_lab.jobs.worker import loop as loop_module
from strategy_lab.jobs.worker import runner as runner_module
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    get_task,
    next_queued_task,
    requeue_running,
    request_task_action,
)

MULTI = {
    "sheet": {"timeframes": ["M5", "M15"]},
    "search": {"directions": ["long", "both"], "stop_types": ["points", "percent"]},
    "strategy": {"exit_modes": ["no_signal_exit"]},
}


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def renewal_project(tmp_path, name):
    project = make_project(tmp_path, name=name, **MULTI)
    task = make_task(project)
    return project, task


def set_requested(data_path, task_id):
    with open_database(data_path) as database:
        with write_transaction(database) as connection:
            connection.execute(
                "UPDATE tasks SET run_requested = 1 WHERE id = ?", (task_id,)
            )


def stop_handles(handles):
    for handle in handles:
        try:
            handle.stop()
        except Exception:
            pass


def test_renewal_keeps_lines_and_continues_without_api(tmp_path, monkeypatch):
    plain_project, plain_task = renewal_project(tmp_path, "plain")
    monkeypatch.delenv(WORKER_RENEW_ENV, raising=False)
    monkeypatch.setattr(
        loop_module,
        "start_worker",
        lambda root: (_ for _ in ()).throw(AssertionError("no successor")),
    )
    run_worker(plain_project.root, stream=Quiet())
    plain = get_task(plain_project.data_path, plain_task.id)
    assert plain.state == "done"

    project, task = renewal_project(tmp_path, "renew")
    monkeypatch.setenv(WORKER_RENEW_ENV, "1")
    real_start = worker_process.start_worker
    handles = []

    def tracked(root):
        handle = real_start(root)
        handles.append(handle)
        return handle

    monkeypatch.setattr(loop_module, "start_worker", tracked)
    try:
        answer = run_worker(project.root, stream=Quiet())
        assert answer["tasks"][0]["state"] == "queued"
        assert len(handles) == 1
        wait_for(lambda: get_task(project.data_path, task.id).state == "done", 180)
        wait_for(lambda: not handles[0].is_alive(), 180)
    finally:
        stop_handles(handles)
    renewed = get_task(project.data_path, task.id)
    assert renewed.state == "done"
    from results_support import expected_lines

    assert expected_lines(project, task.id) == expected_lines(
        plain_project, plain_task.id
    )


def test_last_round_does_not_renew(tmp_path, monkeypatch):
    project = make_project(tmp_path, name="single")
    task = make_task(project)
    monkeypatch.setenv(WORKER_RENEW_ENV, "1")
    monkeypatch.setattr(runner_module, "ROUNDS_BEFORE_RENEWAL", 1)
    handles = []
    real_start = worker_process.start_worker

    def tracked(root):
        handle = real_start(root)
        handles.append(handle)
        return handle

    monkeypatch.setattr(loop_module, "start_worker", tracked)
    try:
        answer = run_worker(project.root, stream=Quiet())
        assert answer["tasks"][0]["state"] == "done"
        assert get_task(project.data_path, task.id).state == "done"
    finally:
        stop_handles(handles)


@pytest.mark.parametrize(
    "action,expected", [("pause", "paused"), ("cancel", "cancelled")]
)
def test_pause_or_cancel_wins_at_boundary(tmp_path, monkeypatch, action, expected):
    project, task = renewal_project(tmp_path, action)
    monkeypatch.setenv(WORKER_RENEW_ENV, "1")
    real_record = runner_module.record_round_result

    def record(*args, **kwargs):
        result = real_record(*args, **kwargs)
        if args[2] == 5:
            request_task_action(project.data_path, task.id, action)
        return result

    monkeypatch.setattr(runner_module, "record_round_result", record)
    monkeypatch.setattr(
        loop_module,
        "start_worker",
        lambda root: (_ for _ in ()).throw(AssertionError("no successor")),
    )
    answer = run_worker(project.root, stream=Quiet())
    final = get_task(project.data_path, task.id)
    assert final.state == expected
    assert final.pending_request is None
    assert answer["tasks"][0]["state"] == expected
    done = [
        row for row in list_rounds(project.data_path, task.id) if row.state == "done"
    ]
    assert len(done) == 5


def test_requeue_order_and_recovery(tmp_path):
    project = make_project(tmp_path, name="order", candles=False, marker=False)
    first = create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        configuration={"marker": "keep"},
        run_requested=True,
    )
    second = make_task(project)
    assert change_state(project.data_path, first.id, "queued", "running")
    assert requeue_running(project.data_path, first.id) == "queued"
    queued = next_queued_task(project.data_path)
    assert queued.id == first.id
    task = get_task(project.data_path, first.id)
    assert task.configuration == {"marker": "keep"}
    assert task.run_requested is True
    assert task.started_at is not None
    with worker_session(project.data_path):
        pass
    recovered = get_task(project.data_path, first.id)
    assert recovered.state == "queued"
    assert recovered.failure_code is None


def test_watcher_race_is_quiet(tmp_path, monkeypatch):
    project, task = renewal_project(tmp_path, "race")
    set_requested(project.data_path, task.id)
    monkeypatch.setenv(WORKER_RENEW_ENV, "1")
    handles = []
    real_start = worker_process.start_worker

    def tracked(root):
        handle = real_start(root)
        handles.append(handle)
        return handle

    watcher = QueueWatcher(project.root, opener=tracked, interval=0.01)

    def collide(root):
        watcher.check()
        return tracked(root)

    monkeypatch.setattr(loop_module, "start_worker", collide)
    results = []
    errors = []

    def target():
        try:
            results.append(run_worker(project.root, stream=Quiet()))
        except BaseException as exc:
            errors.append(exc)

    try:
        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        thread.join(timeout=180)
        assert not thread.is_alive() and not errors, errors
        wait_for(lambda: get_task(project.data_path, task.id).state == "done", 180)
        wait_for(lambda: not worker_lock_held(project.data_path), 180)
        state = watcher.state()
        assert state["last_error"] is None
        assert len(handles) >= 1
        for handle in handles:
            if not handle.is_alive():
                assert handle.exit_result() is None
    finally:
        stop_handles(handles)
        for handle in handles:
            wait_for(lambda: not handle.is_alive(), 30)
