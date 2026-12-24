from datetime import datetime, timezone

import pytest
from job_support import make_project, make_task

from strategy_lab.jobs.prepare import setup
from strategy_lab.jobs.prepare.setup import prepare_task
from strategy_lab.jobs.state.folders import resolve_task_folder
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.queue.tasks import (
    change_state,
    get_task,
    update_task,
)
from trading_core.instruments.clock import local_day


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def running_task(project, **kwargs):
    task = make_task(project, **kwargs)
    assert change_state(project.data_path, task.id, "queued", "running")
    return task


def project_sheet(project):
    from trading_core.instruments.model import Instrument

    return Instrument(**{name: project.sheet[name] for name in Instrument.model_fields})


def today(project):
    return local_day(datetime.now(timezone.utc), project_sheet(project)).isoformat()


def test_first_start_uses_start_day_in_instrument_timezone(tmp_path, monkeypatch):
    project = make_project(
        tmp_path,
        sheet={"timezone": "America/Sao_Paulo"},
    )
    task = running_task(project)
    monkeypatch.setattr(setup, "import_if_due", lambda *args, **kwargs: None)
    moment = datetime(2026, 12, 24, 2, 30, tzinfo=timezone.utc)
    day = local_day(moment, project_sheet(project)).isoformat()
    assert day == "2026-12-23"
    result = prepare_task(
        project.root,
        project.data_path,
        task.id,
        "sig",
        now=moment,
        checkpoint=lambda: None,
    )
    stored = get_task(project.data_path, task.id)
    assert stored.result_folder == (f"searches/alpha/channel_breakout/0001_{day}")
    assert result.task.result_folder == stored.result_folder
    assert (project.data_path / stored.result_folder).is_dir()
    assert not (project.data_path / "tasks").exists()


def test_result_folder_is_kept_on_resume_on_later_day(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = running_task(project)
    monkeypatch.setattr(setup, "import_if_due", lambda *args, **kwargs: None)
    first = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    prepare_task(
        project.root,
        project.data_path,
        task.id,
        "sig",
        now=first,
        checkpoint=lambda: None,
    )
    stored = get_task(project.data_path, task.id)
    day_one = stored.result_folder
    assert day_one == "searches/alpha/channel_breakout/0001_2026-12-24"
    second = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
    prepare_task(
        project.root,
        project.data_path,
        task.id,
        "sig",
        now=second,
        checkpoint=lambda: None,
    )
    assert get_task(project.data_path, task.id).result_folder == day_one
    assert (project.data_path / day_one).is_dir()


def test_two_tasks_same_strategy_and_instrument_share_parents(tmp_path):
    project = make_project(
        tmp_path,
        device={"max_parallel_jobs": 2, "cores": 2, "signal_cache_mb": 8},
    )
    first = make_task(project)
    second = make_task(project)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert sorted(item["state"] for item in answer["tasks"]) == ["done", "done"]
    one = get_task(project.data_path, first.id)
    two = get_task(project.data_path, second.id)
    assert one.result_folder == f"searches/alpha/channel_breakout/0001_{today(project)}"
    assert two.result_folder == f"searches/alpha/channel_breakout/0002_{today(project)}"
    assert (project.data_path / one.result_folder).is_dir()
    assert (project.data_path / two.result_folder).is_dir()
    assert one.result_folder != two.result_folder
    assert (project.data_path / "searches/alpha/channel_breakout").is_dir()
    assert (
        project.data_path
        / one.result_folder
        / "M1"
        / "long-points-no_signal_exit.regions.parquet"
    ).is_file()
    assert (
        project.data_path
        / one.result_folder
        / "M1"
        / "long-points-no_signal_exit.lines.parquet"
    ).is_file()


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "tasks/1",
        "searches/alpha/channel_breakout/1_2026-12-24",
        "searches/alpha/channel_breakout/00001_2026-12-24",
        "searches/alpha/channel_breakout/0001_2026-13-01",
        "searches/alpha/channel_breakout/0001_2026-02-30",
        "searches/alpha/channel_breakout/0002_2026-12-24",
        "searches/alpha/channel_breakout/0001_2026-12-24/x",
        "searches/alpha/Channel_Breakout/0001_2026-12-24",
        "searches/Alpha/channel_breakout/0001_2026-12-24",
        "searches/alpha/channel_breakout/0001_2026-12-24\\",
        "searches/alpha/channel_breakout/0001_2026-12-24/",
        "searches/../channel_breakout/0001_2026-12-24",
        "searches\\alpha\\channel_breakout\\0001_2026-12-24",
        "/searches/alpha/channel_breakout/0001_2026-12-24",
        "other/alpha/channel_breakout/0001_2026-12-24",
        "searches/alpha/channel_breakout/0001_٢٠٢٦-١٢-٢٤",
        "searches/alpha/channel_breakout/٠٠٠١_2026-12-24",
    ],
)
def test_resolver_refuses_paths_outside_new_shape(tmp_path, value):
    root = tmp_path / "data"
    target = root / "searches/alpha/channel_breakout/0001_2026-12-24"
    target.mkdir(parents=True)
    assert resolve_task_folder(root, 1, value) is None


def test_resolver_accepts_exact_new_shape(tmp_path):
    root = tmp_path / "data"
    expected = root / "searches/alpha/channel_breakout/0001_2026-12-24"
    assert (
        resolve_task_folder(root, 1, "searches/alpha/channel_breakout/0001_2026-12-24")
        == expected
    )


def test_update_task_old_path_differs_from_resolver(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    task = make_task(project)
    update_task(project.data_path, task.id, result_folder=f"tasks/{task.id}")
    assert (
        resolve_task_folder(
            project.data_path,
            task.id,
            get_task(project.data_path, task.id).result_folder,
        )
        is None
    )
