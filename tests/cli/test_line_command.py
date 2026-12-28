import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jobs"))

from job_support import make_project, make_task
from line_support import Quiet

from strategy_lab.jobs.manage.line import compute_line
from strategy_lab.jobs.prepare.signature import code_signature
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.mining.files.line_ids import format_line_id
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task


def run_search(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    answer = run_worker(
        project.root,
        stream=Quiet(),
        signature=code_signature(),
    )
    assert answer["tasks"][0]["state"] == "done"
    rounds = list_rounds(project.data_path, task.id)
    folder = project.data_path / get_task(project.data_path, task.id).result_folder
    stored = read_round(folder, rounds[0].round_key)
    assert stored.lines
    return project, task, format_line_id(1, 0)


def test_search_line_prints_contract_object(run, tmp_path):
    project, task, line_id = run_search(tmp_path)
    code, out, err = run(["search", "line", str(task.id), line_id], project.root)
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload == compute_line(project.root, task.id, line_id)
    assert set(payload) == {"line", "check", "trades", "equity"}
    assert payload["check"]["result"] == "equal"
    assert payload["equity"]


def test_search_line_errors_are_json(run, tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    task = make_task(project)
    code, out, err = run(["search", "line", str(task.id), "bad"], project.root)
    assert (code, out) == (1, "")
    payload = json.loads(err)
    assert payload["code"] == "line_not_found"
    assert payload["message"] and payload["hint"]
    code, out, err = run(["search", "line", str(task.id), "1-0"], project.root)
    assert (code, out) == (1, "")
    assert json.loads(err)["code"] == "round_not_finished"
    code, out, err = run(["search", "line", "999", "1-0"], project.root)
    assert (code, out) == (1, "")
    assert json.loads(err)["code"] == "task_not_found"
