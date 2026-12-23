import pytest
from job_support import instrument_model, make_project, make_task, write_json
from source_support import source_path, write_source

from strategy_lab.errors import SlabError
from strategy_lab.importing import import_candles
from strategy_lab.importing.importer import SETTINGS_HINT
from strategy_lab.jobs.manage.remove import delete_job
from strategy_lab.jobs.prepare.setup import prepare_task
from strategy_lab.storage.candles.maintenance import delete_candles
from strategy_lab.storage.candles.pins import pin_task_candles
from strategy_lab.storage.queue.candle_files import list_task_candle_files
from strategy_lab.storage.queue.tasks import change_state, get_task


def running_task(project):
    task = make_task(project)
    assert change_state(project.data_path, task.id, "queued", "running")
    return task


def test_changed_settings_fail_task_after_pin_naming_fields_and_values(tmp_path):
    project = make_project(tmp_path)
    write_json(
        project.root / "configs" / "instruments" / "alpha.json",
        {
            "price_scale": 100,
            "tick_size": 0.01,
            "timezone": "America/Sao_Paulo",
            "clock_offset_minutes": 60,
        },
    )
    task = running_task(project)
    with pytest.raises(SlabError) as info:
        prepare_task(
            project.root, project.data_path, task.id, "sig", checkpoint=lambda: None
        )
    error = info.value
    assert error.code == "source_invalid"
    assert error.hint == SETTINGS_HINT
    assert "price_scale" in error.message
    assert "1" in error.message and "100" in error.message
    assert "timezone" in error.message and "UTC" in error.message
    assert "America/Sao_Paulo" in error.message
    assert "clock_offset_minutes" in error.message
    assert "0" in error.message and "60" in error.message
    stored = get_task(project.data_path, task.id)
    assert stored.configuration is None
    assert stored.code_signature is None
    assert stored.total_rounds is None
    assert stored.result_folder is None
    assert list_task_candle_files(project.data_path, task.id)


def test_failed_settings_task_recovers_after_deleting_task_candles_and_importing(
    tmp_path,
):
    project = make_project(tmp_path)
    changed = {
        "price_scale": 100,
        "tick_size": 0.01,
        "timezone": "America/Sao_Paulo",
        "clock_offset_minutes": 60,
    }
    write_json(project.root / "configs" / "instruments" / "alpha.json", changed)
    write_source(project.root)
    task = running_task(project)
    with pytest.raises(SlabError) as info:
        prepare_task(project.root, project.data_path, task.id, "sig")
    assert info.value.code == "source_invalid"
    with pytest.raises(SlabError) as blocked:
        delete_candles(project.data_path, "alpha")
    assert blocked.value.code == "candles_in_use"
    assert str(task.id) in blocked.value.message
    assert delete_job(project.root, task.id)["deleted"] is True
    deleted = delete_candles(project.data_path, "alpha")
    assert deleted.deleted_months == 2
    sheet = {**project.sheet, **changed}
    imported = import_candles(
        project.data_path, source_path(project.root), "alpha", instrument_model(sheet)
    )
    assert imported.total > 0
    second = running_task(project)
    result = prepare_task(
        project.root, project.data_path, second.id, "sig", checkpoint=lambda: None
    )
    assert result.task.state == "running"
    saved = get_task(project.data_path, second.id)
    assert saved.configuration["instrument"]["price_scale"] == 100
    assert saved.configuration["instrument"]["timezone"] == "America/Sao_Paulo"
    assert saved.configuration["instrument"]["clock_offset_minutes"] == 60


def test_reused_pin_with_changed_settings_is_refused(tmp_path):
    project = make_project(tmp_path)
    task = running_task(project)
    pin_task_candles(
        project.data_path, task.id, instrument_model(project.sheet).holdout_months
    )
    write_json(
        project.root / "configs" / "instruments" / "alpha.json",
        {"timezone": "America/Sao_Paulo"},
    )
    with pytest.raises(SlabError) as info:
        prepare_task(
            project.root, project.data_path, task.id, "sig", checkpoint=lambda: None
        )
    assert info.value.code == "source_invalid"
    assert "timezone" in info.value.message
    assert "UTC" in info.value.message and "America/Sao_Paulo" in info.value.message
    stored = get_task(project.data_path, task.id)
    assert stored.configuration is None
    assert stored.code_signature is None


def test_tick_size_change_keeps_existing_pins_and_prepares(tmp_path):
    project = make_project(tmp_path)
    write_json(
        project.root / "configs" / "instruments" / "alpha.json",
        {"tick_size": 2},
    )
    task = running_task(project)
    result = prepare_task(
        project.root, project.data_path, task.id, "sig", checkpoint=lambda: None
    )
    stored = get_task(project.data_path, task.id)
    assert stored.configuration["instrument"]["tick_size"] == 2
    assert stored.configuration["instrument"]["price_scale"] == 1
    assert result.job.sheet.tick_size == 2
    pins = list_task_candle_files(project.data_path, task.id)
    assert pins and {item.price_scale for item in pins} == {1}
