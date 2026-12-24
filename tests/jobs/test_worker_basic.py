import json
import time
from datetime import datetime, timezone
from pathlib import Path

from job_support import (
    INSTRUMENT,
    STRATEGY_NAME,
    instrument_model,
    make_project,
    make_task,
    result_folder,
    tree_hashes,
)

from strategy_lab.jobs.worker import loop as loop_module
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.queue.attempts import list_attempts
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import delete_task, get_task, list_tasks
from trading_core.instruments.clock import local_day


class Capture:
    def __init__(self, terminal=True):
        self.terminal = terminal
        self.parts = []

    def isatty(self):
        return self.terminal

    def write(self, text):
        self.parts.append(text)

    def flush(self):
        pass

    def text(self):
        return "".join(self.parts)


def test_worker_runs_a_search_task_to_done(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    stream = Capture(terminal=True)
    answer = run_worker(project.root, stream=stream, width=120, signature="sig")
    final = get_task(project.data_path, task.id)
    assert final.state == "done"
    assert final.code_signature == "sig"
    assert final.result_folder == result_folder(project, task.id)
    assert final.configuration is not None
    assert answer == {
        "status": "ok",
        "tasks": [
            {
                "id": task.id,
                "state": "done",
                "failure_code": None,
                "failure_message": None,
            }
        ],
        "warnings": [],
        "recovered": [],
    }
    rounds = list_rounds(project.data_path, task.id)
    assert len(rounds) == 1
    assert rounds[0].state == "done"
    assert rounds[0].summary["tests"] == 6
    assert rounds[0].summary["find_count"] >= 0
    folder = project.data_path / final.result_folder
    files = sorted(path.name for path in folder.rglob("*.parquet"))
    assert len(files) == 2
    assert folder.is_dir()
    assert "done" in stream.text()
    assert STRATEGY_NAME in stream.text()
    assert INSTRUMENT in stream.text()
    attempts = list_attempts(project.data_path)
    assert len(attempts) == 1
    assert (
        attempts[0].attempt_date
        == local_day(
            datetime.now(timezone.utc), instrument_model(project.sheet)
        ).isoformat()
    )
    assert attempts[0].tests == 6


def test_attempt_date_uses_instrument_local_day(tmp_path, monkeypatch):
    from datetime import date

    from strategy_lab.jobs.prepare.import_guard import write_import_day
    from strategy_lab.jobs.worker import runner as runner_module

    project = make_project(
        tmp_path,
        sheet={"timezone": "America/Sao_Paulo", "clock_offset_minutes": 0},
    )
    write_import_day(project.data_path, "alpha", date(2026, 1, 1))
    task = make_task(project)
    fixed = datetime(2026, 1, 2, 1, 0, tzinfo=timezone.utc)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed

    monkeypatch.setattr(runner_module, "datetime", FrozenDateTime)
    answer = run_worker(project.root, stream=Capture(terminal=False), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    attempts = list_attempts(project.data_path)
    assert len(attempts) == 1
    assert attempts[0].attempt_date == "2026-01-01"
    assert get_task(project.data_path, task.id).state == "done"


def test_worker_answer_and_screen_without_terminal(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    stream = Capture(terminal=False)
    answer = run_worker(project.root, stream=stream, signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    assert stream.text() == ""
    assert get_task(project.data_path, task.id).state == "done"
    assert len(list_tasks(project.data_path)) == 1


def test_empty_queue_finishes_immediately(tmp_path):
    project = make_project(tmp_path)
    stream = Capture(terminal=False)
    answer = run_worker(project.root, stream=stream, signature="sig")
    assert answer == {
        "status": "ok",
        "tasks": [],
        "warnings": [],
        "recovered": [],
    }
    assert stream.text() == ""


def test_import_failure_with_stored_candles_warns_and_continues(tmp_path):
    project = make_project(tmp_path)
    marker = project.data_path / "import_days" / f"{INSTRUMENT}.txt"
    marker.unlink()
    task = make_task(project)
    stream = Capture(terminal=True)
    answer = run_worker(project.root, stream=stream, width=120, signature="sig")
    assert get_task(project.data_path, task.id).state == "done"
    assert len(answer["warnings"]) == 1
    warning = answer["warnings"][0]
    assert warning["task_id"] == task.id
    assert warning["code"]
    assert warning["message"]
    assert warning["code"] in stream.text()
    assert "warning" in stream.text().lower()
    assert not marker.exists()


def test_import_failure_without_stored_candles_fails_task(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    task = make_task(project)
    stream = Capture(terminal=False)
    answer = run_worker(project.root, stream=stream, signature="sig")
    final = get_task(project.data_path, task.id)
    assert final.state == "failed"
    assert final.failure_code == "source_not_found"
    assert final.failure_message
    assert answer["tasks"][0]["state"] == "failed"
    assert answer["tasks"][0]["failure_code"] == "source_not_found"


def test_two_tasks_run_in_order_and_keep_separate_folders(tmp_path):
    project = make_project(tmp_path)
    first = make_task(project)
    second = make_task(project)
    answer = run_worker(project.root, signature="sig")
    assert [item["id"] for item in answer["tasks"]] == [first.id, second.id]
    assert get_task(project.data_path, first.id).state == "done"
    assert get_task(project.data_path, second.id).state == "done"
    first_folder = project.data_path / result_folder(project, first.id)
    second_folder = project.data_path / result_folder(project, second.id)
    assert tree_hashes(first_folder) == tree_hashes(second_folder)
    assert tree_hashes(first_folder)


def test_deleted_task_folder_is_never_reused(tmp_path):
    project = make_project(tmp_path)
    first = make_task(project)
    run_worker(project.root, signature="sig")
    assert delete_task(project.data_path, first.id) is True
    second = make_task(project)
    assert second.id > first.id
    run_worker(project.root, signature="sig")
    final = get_task(project.data_path, second.id)
    assert final.state == "done"
    assert final.result_folder == result_folder(project, second.id)
    assert final.result_folder != result_folder(project, first.id)
    assert tree_hashes(project.data_path / final.result_folder)


def test_code_signature_is_calculated_once_per_worker(tmp_path, monkeypatch):
    calls = []
    original = loop_module.code_signature

    def counted(*args, **kwargs):
        calls.append(1)
        return "fixed-signature"

    monkeypatch.setattr(loop_module, "code_signature", counted)
    project = make_project(tmp_path)
    first = make_task(project)
    second = make_task(project)
    answer = run_worker(project.root, stream=Capture(terminal=False))
    assert len(calls) == 1
    assert answer["tasks"][0]["state"] == "done"
    assert answer["tasks"][1]["state"] == "done"
    assert get_task(project.data_path, first.id).code_signature == "fixed-signature"
    assert get_task(project.data_path, second.id).code_signature == "fixed-signature"
    assert original is not None
