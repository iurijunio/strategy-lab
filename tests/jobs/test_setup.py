import json
from pathlib import Path

import numpy as np
import pytest
from job_support import make_project, make_task, result_folder

from strategy_lab.errors import SlabError
from strategy_lab.jobs.prepare.import_guard import ImportWarning
from strategy_lab.jobs.prepare import setup
from strategy_lab.jobs.prepare.setup import prepare_task
from strategy_lab.jobs.state.control import TaskCancelled
from strategy_lab.storage.queue.tasks import change_state, get_task
from trading_core.contracts.strategy import Strategy
from trading_core.strategies.channel_breakout import strategy as real_strategy


def running_task(project, **kwargs):
    task = make_task(project, **kwargs)
    assert change_state(project.data_path, task.id, "queued", "running")
    return task


def test_first_start_saves_snapshot_plan_signature_and_folder(tmp_path):
    project = make_project(tmp_path)
    task = running_task(project)
    result = prepare_task(
        project.root, project.data_path, task.id, "sig-1", checkpoint=lambda: None
    )
    stored = get_task(project.data_path, task.id)
    assert result.task.id == task.id
    assert stored.code_signature == "sig-1"
    assert stored.configuration is not None
    assert set(stored.configuration) == {"strategy", "search", "instrument"}
    assert stored.configuration["search"]["max_tests_per_round"] == 50
    assert stored.configuration["instrument"]["tick_size"] == 1
    assert stored.total_rounds == len(result.job.plan.rounds)
    assert stored.total_rounds == 1
    assert stored.result_folder == result_folder(project, task.id)
    assert (project.data_path / stored.result_folder).is_dir()
    assert stored.candle_signature and stored.holdout_cut
    assert result.warnings == ()
    assert result.job.plan.total_rounds == stored.total_rounds


def test_resume_uses_saved_copy_only(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = running_task(project)
    first = prepare_task(
        project.root, project.data_path, task.id, "sig-1", checkpoint=lambda: None
    )
    search_path = project.root / "configs" / "defaults" / "search.json"
    data = json.loads(search_path.read_text(encoding="utf-8"))
    data["max_tests_per_round"] = 999
    search_path.write_text(json.dumps(data), encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError("resume must not import or read configuration")

    monkeypatch.setattr(setup, "import_if_due", forbidden)
    monkeypatch.setattr(setup, "load_config", forbidden)
    second = prepare_task(
        project.root, project.data_path, task.id, "sig-1", checkpoint=lambda: None
    )
    assert second.warnings == ()
    assert second.job.search.max_tests_per_round == 50
    assert second.job.plan.rounds == first.job.plan.rounds
    assert get_task(project.data_path, task.id).configuration == (
        first.task.configuration
    )


def test_changed_code_signature_is_refused(tmp_path):
    project = make_project(tmp_path)
    task = running_task(project, code_signature="old", configuration={"x": 1})
    with pytest.raises(SlabError) as info:
        prepare_task(project.root, project.data_path, task.id, "new")
    assert info.value.code == "code_changed"
    assert info.value.message and info.value.hint


def test_import_warning_is_returned(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = running_task(project)
    warning = ImportWarning("source_not_found", "missing source")
    monkeypatch.setattr(setup, "import_if_due", lambda *a, **k: warning)
    result = prepare_task(
        project.root, project.data_path, task.id, "sig", checkpoint=lambda: None
    )
    assert result.warnings == (warning,)


def test_import_failure_without_candles_fails_task(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False)
    task = running_task(project)

    def fail(*args, **kwargs):
        raise SlabError("source_not_found", "missing source", "fix source")

    monkeypatch.setattr(setup, "import_if_due", fail)
    with pytest.raises(SlabError) as info:
        prepare_task(project.root, project.data_path, task.id, "sig")
    assert info.value.code == "source_not_found"
    stored = get_task(project.data_path, task.id)
    assert stored.configuration is None
    assert stored.code_signature is None


def test_strategy_that_cannot_use_threads_is_refused(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = running_task(project)

    def bad_signal(
        open_,
        high,
        low,
        close,
        volume,
        tick,
        point,
        channel_period,
        offset_ticks,
        min_width_points,
    ):
        size = close.shape[0]
        return np.zeros(size, dtype=np.bool_), np.zeros(size, dtype=np.bool_)

    from numba import njit

    bad = Strategy(
        name="channel_breakout",
        label="Bad",
        params=real_strategy.params,
        warmup=real_strategy.warmup,
        signal=njit(bad_signal),
    )
    monkeypatch.setattr(setup.strategy_registry, "get_strategy", lambda name: bad)
    with pytest.raises(SlabError) as info:
        prepare_task(project.root, project.data_path, task.id, "sig")
    assert info.value.code == "strategy_invalid"
    assert "nogil" in (info.value.message + info.value.hint)
    assert "channel_breakout" in info.value.message


def test_checkpoint_after_import_stops_before_pin(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = running_task(project)
    events = []

    def fake_import(*args, **kwargs):
        events.append("import")
        return None

    def fake_pin(*args, **kwargs):
        events.append("pin")
        raise AssertionError("pin must not run after cancel")

    calls = 0

    def checkpoint():
        nonlocal calls
        calls += 1
        events.append(f"checkpoint{calls}")
        if calls == 2:
            raise TaskCancelled()

    monkeypatch.setattr(setup, "import_if_due", fake_import)
    monkeypatch.setattr(setup, "pin_task_candles", fake_pin)
    with pytest.raises(TaskCancelled):
        prepare_task(
            project.root,
            project.data_path,
            task.id,
            "sig",
            checkpoint=checkpoint,
        )
    assert events == ["checkpoint1", "import", "checkpoint2"]
    assert get_task(project.data_path, task.id).configuration is None
