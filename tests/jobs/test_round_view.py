import pytest
from job_support import make_project, make_task

from strategy_lab.cli.main import main
from strategy_lab.jobs.manage.view import list_jobs, show_job
from strategy_lab.storage.queue.rounds import (
    list_rounds,
    start_round,
    update_round_progress,
)
from strategy_lab.storage.queue.tasks import change_state

ROUND_KEY = "M1:long:points:stop_multiple:no_signal_exit"


def make_interrupted(project, target):
    task = make_task(project)
    assert change_state(project.data_path, task.id, "queued", "running")
    start_round(project.data_path, task.id, 1, ROUND_KEY)
    assert update_round_progress(project.data_path, task.id, 1, tests=12, find_count=3)
    assert change_state(project.data_path, task.id, "running", "failed")
    if target == "cancelled":
        assert change_state(project.data_path, task.id, "failed", "queued")
        assert change_state(project.data_path, task.id, "queued", "running")
        assert change_state(project.data_path, task.id, "running", "cancelled")
    elif target == "resumed":
        assert change_state(project.data_path, task.id, "failed", "queued")
    return task


@pytest.mark.parametrize("target", ["cancelled", "failed", "resumed"])
def test_view_shows_interrupted_round_and_hides_active_progress(tmp_path, target):
    project = make_project(tmp_path)
    task = make_interrupted(project, target)
    shown = show_job(project.root, task.id)
    assert shown["current_round"] is None
    assert shown["current_tests"] is None
    assert shown["find_count"] is None
    assert shown["rounds"][0]["state"] == "interrupted"
    assert shown["rounds"][0]["tests"] == 12
    assert shown["rounds"][0]["find_count"] == 3
    listed = list_jobs(project.root)["tasks"]
    assert len(listed) == 1
    assert listed[0]["current_round"] is None
    assert listed[0]["current_tests"] is None
    assert listed[0]["find_count"] is None
    stored = list_rounds(project.data_path, task.id)
    assert stored[0].state == "running"
    assert stored[0].summary["tests"] == 12
    assert stored[0].summary["find_count"] == 3


@pytest.mark.parametrize("target", ["cancelled", "failed", "resumed"])
def test_show_text_marks_round_interrupted_and_keeps_partial_counts(
    tmp_path, target, capsys, monkeypatch
):
    monkeypatch.setenv("COLUMNS", "120")
    project = make_project(tmp_path)
    task = make_interrupted(project, target)
    capsys.readouterr()
    code = main(["jobs", "show", str(task.id), "--text"], root=project.root)
    out = capsys.readouterr().out
    assert code == 0
    assert "interrupted" in out
    assert "None" not in out
    assert "12" in out
    monkeypatch.setenv("COLUMNS", "30")
    capsys.readouterr()
    code = main(["jobs", "show", str(task.id), "--text"], root=project.root)
    out = capsys.readouterr().out
    assert code == 0
    assert "interrupted" in out
    assert "None" not in out
    assert "12" in out
    assert "3" in out


@pytest.mark.parametrize("target", ["cancelled", "failed", "resumed"])
def test_list_text_does_not_report_active_progress_for_finished_task(
    tmp_path, target, capsys, monkeypatch
):
    monkeypatch.setenv("COLUMNS", "120")
    project = make_project(tmp_path)
    make_interrupted(project, target)
    capsys.readouterr()
    code = main(["jobs", "list", "--text"], root=project.root)
    out = capsys.readouterr().out
    assert code == 0
    assert "None" not in out
    assert "interrupted" not in out
