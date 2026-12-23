import threading
import time

import pytest
from job_support import (
    INSTRUMENT,
    instrument_model,
    make_project,
    make_task,
    tree_hashes,
)
from source_support import source_path, write_source
from worker_support import slow_evaluate, wait_for

from strategy_lab.importing import import_candles
from strategy_lab.jobs.worker import runner
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.candles.catalog import list_entries
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def normalized(summary):
    values = dict(summary)
    values.pop("elapsed_seconds", None)
    return values


def test_import_during_search_does_not_change_result(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False)
    write_source(project.root)
    first = make_task(project)
    baseline = run_worker(project.root, stream=Quiet(), signature="sig")
    assert baseline["tasks"][0]["state"] == "done"
    second = make_task(project)
    slow_evaluate(monkeypatch, delay=0.08)
    results = []

    def target():
        results.append(run_worker(project.root, stream=Quiet(), signature="sig"))

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    wait_for(
        lambda: any(
            row.state == "running" for row in list_rounds(project.data_path, second.id)
        ),
        timeout=40,
    )
    write_source(project.root, extra=True)
    imported = import_candles(
        project.data_path,
        source_path(project.root),
        INSTRUMENT,
        instrument_model(project.sheet),
    )
    assert imported.added == 1
    assert "2025-01" in imported.months_written
    assert get_task(project.data_path, second.id).state == "running"
    entries = {item.month: item for item in list_entries(project.data_path, INSTRUMENT)}
    assert entries["2025-01"].version == 2
    assert (project.data_path / "candles/alpha/2025-01/v1.parquet").is_file()
    assert (project.data_path / "candles/alpha/2025-01/v2.parquet").is_file()
    thread.join(timeout=60)
    assert not thread.is_alive()
    assert results[0]["tasks"][0]["state"] == "done"
    assert get_task(project.data_path, second.id).state == "done"
    first_rounds = list_rounds(project.data_path, first.id)
    second_rounds = list_rounds(project.data_path, second.id)
    assert len(first_rounds) == len(second_rounds) == 1
    assert first_rounds[0].round_key == second_rounds[0].round_key
    assert normalized(first_rounds[0].summary) == normalized(second_rounds[0].summary)
    assert tree_hashes(project.data_path / f"tasks/{first.id}") == tree_hashes(
        project.data_path / f"tasks/{second.id}"
    )


def test_progress_database_writes_are_throttled_for_fast_batches(tmp_path, monkeypatch):
    project = make_project(
        tmp_path,
        search={"batch_size": 2},
        sheet={"stop_points": {"default": {"from": 100, "to": 600, "step": 100}}},
    )
    task = make_task(project)
    calls = []
    original = runner.update_round_progress

    def record(*args, **kwargs):
        calls.append((args, kwargs))
        return original(*args, **kwargs)

    monkeypatch.setattr(runner, "update_round_progress", record)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    assert calls
    assert len(calls) < 18
    assert len(calls) <= 2
