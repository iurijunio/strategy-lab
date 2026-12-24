import json
import threading
import time

import numpy as np
import pytest
from job_support import make_project, make_task, write_json
from worker_support import slow_evaluate, wait_for

from strategy_lab.errors import SlabError
from strategy_lab.jobs.prepare import setup
from strategy_lab.jobs.prepare.setup import prepare_task
from strategy_lab.jobs.state.resume import resume_task
from strategy_lab.jobs.worker import runner
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.jobs.worker.candles import CandlePool
from strategy_lab.platform import hardware
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import (
    change_state,
    get_task,
    request_task_action,
)
from trading_core.contracts.strategy import Strategy
from trading_core.strategies.channel_breakout import strategy as real_strategy


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def run_in_thread(root, signature="sig"):
    results = []
    errors = []

    def target():
        try:
            results.append(run_worker(root, stream=Quiet(), signature=signature))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread, results, errors


def test_pause_waits_current_round_and_resume_continues(tmp_path, monkeypatch):
    project = make_project(
        tmp_path,
        strategy={"exit_modes": ["no_signal_exit", "opposite_signal"]},
    )
    task = make_task(project)
    slow_evaluate(monkeypatch, delay=0.05)
    thread, results, errors = run_in_thread(project.root)

    def running_round():
        rounds = list_rounds(project.data_path, task.id)
        return len(rounds) == 1 and rounds[0].state == "running"

    wait_for(running_round)
    assert request_task_action(project.data_path, task.id, "pause")
    thread.join(timeout=40)
    assert not thread.is_alive() and not errors, errors
    assert results[0]["tasks"][0]["state"] == "paused"
    paused = get_task(project.data_path, task.id)
    assert paused.state == "paused"
    rounds = list_rounds(project.data_path, task.id)
    assert len(rounds) == 1 and rounds[0].state == "done"
    folder = project.data_path / paused.result_folder
    assert len(list(folder.rglob("*.parquet"))) == 2

    marker = project.data_path / "import_days" / "alpha.txt"
    marker.unlink()
    search_path = project.root / "configs" / "defaults" / "search.json"
    search_data = json.loads(search_path.read_text(encoding="utf-8"))
    search_data["max_tests_per_round"] = 999
    write_json(search_path, search_data)
    strategy_path = (
        project.root / "configs" / "defaults" / "strategies" / "channel_breakout.json"
    )
    strategy_data = json.loads(strategy_path.read_text(encoding="utf-8"))
    strategy_data["exit_modes"] = ["no_signal_exit"]
    write_json(strategy_path, strategy_data)
    resumed = resume_task(project.data_path, task.id, "sig")
    assert resumed.state == "queued"
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    done = get_task(project.data_path, task.id)
    assert done.state == "done"
    assert answer["tasks"][0]["state"] == "done"
    assert answer["warnings"] == []
    rounds = list_rounds(project.data_path, task.id)
    assert [row.state for row in rounds] == ["done", "done"]
    assert len(list(folder.rglob("*.parquet"))) == 4


def test_cancel_stops_at_next_batch_without_partial_file(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = make_task(project)
    slow_evaluate(monkeypatch, delay=0.08)
    thread, results, errors = run_in_thread(project.root)
    wait_for(
        lambda: (
            [
                row
                for row in list_rounds(project.data_path, task.id)
                if row.state == "running"
            ]
        )
    )
    assert request_task_action(project.data_path, task.id, "cancel")
    thread.join(timeout=40)
    assert not thread.is_alive() and not errors, errors
    final = get_task(project.data_path, task.id)
    assert final.state == "cancelled"
    assert results[0]["tasks"][0]["state"] == "cancelled"
    folder = project.data_path / final.result_folder
    assert list(folder.rglob("*.parquet")) == []
    assert list(folder.rglob(".tmp-round-*")) == []
    rounds = list_rounds(project.data_path, task.id)
    assert all(row.state != "done" for row in rounds)


def test_cancel_checked_after_import(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = make_task(project)

    def cancel_during_import(data_path, root, name, sheet, **kwargs):
        assert request_task_action(data_path, task.id, "cancel")
        return None

    def forbidden_pin(*args, **kwargs):
        raise AssertionError("pin must not run after cancel")

    monkeypatch.setattr(setup, "import_if_due", cancel_during_import)
    monkeypatch.setattr(setup, "pin_task_candles", forbidden_pin)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    final = get_task(project.data_path, task.id)
    assert final.state == "cancelled"
    assert final.configuration is None
    assert answer["tasks"][0]["state"] == "cancelled"


def test_cancel_checked_before_round_is_committed(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = make_task(project)
    original = runner.run_and_store_round

    def wrapped(folder, prepared, search, **kwargs):
        inner = kwargs["before_commit"]

        def trigger(result):
            assert request_task_action(project.data_path, task.id, "cancel")
            return inner(result)

        kwargs["before_commit"] = trigger
        return original(folder, prepared, search, **kwargs)

    monkeypatch.setattr(runner, "run_and_store_round", wrapped)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    final = get_task(project.data_path, task.id)
    assert final.state == "cancelled"
    assert answer["tasks"][0]["state"] == "cancelled"
    folder = project.data_path / final.result_folder
    assert list(folder.rglob("*.parquet")) == []
    assert all(row.state != "done" for row in list_rounds(project.data_path, task.id))
