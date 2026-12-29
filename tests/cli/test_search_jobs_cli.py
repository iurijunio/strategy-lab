import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jobs"))

from job_support import (
    INSTRUMENT,
    STRATEGY_NAME,
    make_project,
    make_task,
)

from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.queue.attempts import list_attempts
from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    get_task,
)

TWO_ROUNDS = {"exit_modes": ["no_signal_exit", "opposite_signal"]}


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def run_search(project):
    task = make_task(project)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    return task


def widen(capsys_run, argv, root):
    code, out, err = capsys_run(argv, root)
    if code != 0:
        return code, out, err
    return code, json.loads(out), err


def test_search_start_and_errors_are_json(run, tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    code, out, err = run(["search", "start", STRATEGY_NAME, INSTRUMENT], project.root)
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload["id"] == 1
    assert payload["state"] == "queued"
    assert "slab worker" in json.dumps(payload)
    second = json.loads(
        run(["search", "start", STRATEGY_NAME, INSTRUMENT], project.root)[1]
    )
    assert second["id"] > payload["id"]
    code, out, err = run(["search", "start", "missing", INSTRUMENT], project.root)
    assert (code, out) == (1, "")
    assert json.loads(err)["code"] == "strategy_not_found"
    code, out, err = run(["search", "results", "97"], project.root)
    assert (code, out) == (1, "")
    assert json.loads(err)["code"] == "task_not_found"


def test_results_and_export_json_errors(run, tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_search(project)
    code, out, err = run(
        ["search", "results", str(task.id), "--page-size", "100"], project.root
    )
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload["task_id"] == task.id
    assert payload["rounds_finished"] == 2
    assert payload["lines"]
    line = payload["lines"][0]
    assert set(line) >= {
        "id",
        "timeframe",
        "direction",
        "stop_type",
        "target_type",
        "exit_mode",
    }
    assert line["id"] == f"{line['round']}-{line['id'].split('-')[1]}"
    assert line["round_key"].split(":") == [
        line["timeframe"],
        line["direction"],
        line["stop_type"],
        line["target_type"],
        line["exit_mode"],
    ]
    code, out, err = run(
        [
            "search",
            "results",
            str(task.id),
            "--page",
            "9223372036854775807",
            "--page-size",
            "200",
        ],
        project.root,
    )
    assert (code, err) == (0, "")
    huge = json.loads(out)
    assert huge["page"] == 9223372036854775807
    assert huge["page_size"] == 200
    assert huge["total_lines"] == payload["total_lines"]
    assert huge["total_pages"] == 1
    assert huge["lines"] == []
    target = tmp_path / "answer.csv"
    code, out, err = run(
        [
            "search",
            "export",
            str(task.id),
            str(target),
            "--round",
            "2",
            "--sweep",
        ],
        project.root,
    )
    assert (code, err) == (0, "")
    answer = json.loads(out)
    assert answer["lines"] == len(
        [line for line in payload["lines"] if line["round"] == 2 and line["to_scan"]]
    )
    assert answer["file"] == str(target)
    code, out, err = run(["search", "export", str(task.id), str(target)], project.root)
    assert (code, out) == (1, "")
    error = json.loads(err)
    assert error["code"] == "export_file_exists"
    assert error["message"] and error["hint"]


@pytest.mark.parametrize(
    "argv",
    [
        ["search", "results", "1", "--text"],
        ["jobs", "list", "--text"],
        ["jobs", "show", "1", "--text"],
        ["jobs", "list", "extra"],
        ["search", "results", "notanint"],
    ],
)
def test_text_tables_and_wrong_arguments_are_refused(run, tmp_path, argv):
    code, out, err = run(argv, tmp_path)
    assert (code, out) == (2, "")
    assert json.loads(err)["code"] == "usage_error"


def test_jobs_commands_cli_json(run, tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    code, out, err = run(["jobs", "list"], project.root)
    assert (code, err) == (0, "")
    listed = json.loads(out)
    assert listed["tasks"][0]["id"] == task.id
    assert listed["tasks"][0]["state"] == "queued"
    code, out, err = run(["jobs", "show", str(task.id)], project.root)
    assert (code, err) == (0, "")
    shown = json.loads(out)
    assert shown["id"] == task.id
    assert shown["rounds"] == []
    code, out, err = run(["jobs", "pause", str(task.id)], project.root)
    assert (code, err) == (0, "")
    assert json.loads(out)["state"] == "paused"
    code, out, err = run(["jobs", "resume", str(task.id)], project.root)
    assert (code, err) == (0, "")
    assert json.loads(out)["state"] == "queued"
    code, out, err = run(
        ["jobs", "wait", str(task.id), "--timeout", "0.05"], project.root
    )
    assert (code, out) == (1, "")
    assert len(err.strip().splitlines()) == 1
    payload = json.loads(err.strip().splitlines()[-1])
    assert payload["code"] == "wait_timeout"
    assert "no worker" in payload["hint"].lower()
    assert "queue" in payload["hint"].lower()
    assert "slab worker" in err
    code, out, err = run(["jobs", "cancel", str(task.id)], project.root)
    assert (code, err) == (0, "")
    assert json.loads(out)["state"] == "cancelled"
    code, out, err = run(["jobs", "delete", str(task.id)], project.root)
    assert (code, err) == (0, "")
    assert json.loads(out)["deleted"] is True
    assert get_task(project.data_path, task.id) is None
    code, out, err = run(["jobs", "wait", str(task.id)], project.root)
    assert (code, out) == (1, "")
    assert json.loads(err)["code"] == "task_not_found"


def test_cli_search_start_stores_request_click_config_and_no_run_request(run, tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    code, out, err = run(["search", "start", STRATEGY_NAME, INSTRUMENT], project.root)
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert set(payload) == {
        "status",
        "id",
        "strategy",
        "instrument",
        "state",
        "total_rounds",
        "warnings",
        "run",
        "message",
    }
    task = get_task(project.data_path, payload["id"])
    assert task.request == {
        "strategy": STRATEGY_NAME,
        "instrument": INSTRUMENT,
        "changes": {},
    }
    assert task.click_configuration is not None
    assert task.click_configuration["search"]["directions"] == ["long"]
    assert task.run_requested is False


def test_cli_resume_clears_run_requested_on_task_that_had_it_true(run, tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    task = create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        run_requested=True,
    )
    assert change_state(project.data_path, task.id, "queued", "paused")
    assert get_task(project.data_path, task.id).run_requested is True
    code, out, err = run(["jobs", "resume", str(task.id)], project.root)
    assert (code, err) == (0, "")
    assert json.loads(out)["state"] == "queued"
    assert get_task(project.data_path, task.id).run_requested is False


def test_attempts_commands_cli(run, tmp_path):
    project = make_project(tmp_path)
    task = run_search(project)
    code, out, err = run(["attempts", "list"], project.root)
    assert (code, err) == (0, "")
    listed = json.loads(out)
    assert listed["total"] == 1
    assert listed["attempts"][0]["task_id"] == task.id
    assert listed["totals"]["tests"] >= 1
    code, out, err = run(
        ["attempts", "list", "--strategy", "none", "--instrument", INSTRUMENT],
        project.root,
    )
    assert code == 0
    assert json.loads(out)["attempts"] == []
    code, out, err = run(["attempts", "delete"], project.root)
    assert (code, out) == (2, "")
    assert json.loads(err)["code"] == "usage_error"
    code, out, err = run(
        ["attempts", "delete", "--strategy", STRATEGY_NAME], project.root
    )
    assert (code, out) == (1, "")
    payload = json.loads(err)
    assert payload["code"] == "confirmation_required"
    assert payload["count"] == 1
    assert "underestimate" in payload["effect"]
    assert len(list_attempts(project.data_path)) == 1
    code, out, err = run(
        ["attempts", "delete", "--strategy", STRATEGY_NAME, "--yes"], project.root
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["deleted"] == 1
    assert list_attempts(project.data_path) == []
    code, out, err = run(["jobs", "delete", str(task.id)], project.root)
    assert (code, err) == (0, "")
    assert json.loads(out)["attempts_kept"] is True
