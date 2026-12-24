from datetime import datetime

import pytest

from pinned_support import NOW, setup_pinned, write_window
from strategy_lab.importing import import_candles
from strategy_lab.storage.candles.catalog import delete_instrument, list_entries
from strategy_lab.storage.candles.pins import pin_task_candles, read_task_candles
from strategy_lab.storage.candles.reader import (
    holdout_cut_for,
    read_all_candles_without_cut,
)
from strategy_lab.storage.queue.candle_files import list_task_candle_files
from strategy_lab.storage.queue.tasks import create_task, delete_task
import strategy_lab.importing.importer as importer_module


def test_pinned_read_unchanged_after_corrected_import(source, data_path, instrument):
    inst, task, pinned = setup_pinned(source, data_path, instrument)
    before = read_task_candles(data_path, task.id)
    assert pinned.cut == datetime(2026, 1, 15)
    assert len(before.candles) == 1
    assert [entry.version for entry in list_entries(data_path, "alpha")] == [1, 1]
    write_window(source, inst, jan_volume=7)
    result = import_candles(data_path, source.root, "alpha", inst, now=NOW)
    assert result.corrected == 1
    assert result.months_written == ("2026-01",)
    entries = {entry.month: entry for entry in list_entries(data_path, "alpha")}
    assert entries["2026-01"].version == 2
    assert entries["2026-02"].version == 1
    assert (data_path / "candles/alpha/2026-01/v1.parquet").is_file()
    assert (data_path / "candles/alpha/2026-01/v2.parquet").is_file()
    assert (data_path / "candles/alpha/2026-02/v1.parquet").is_file()
    after = read_task_candles(data_path, task.id)
    assert after.candles == before.candles
    assert after.signature == before.signature == pinned.signature
    assert after.cut == before.cut == pinned.cut
    assert (
        after.price_scale,
        after.timezone,
        after.clock_offset_minutes,
    ) == (
        before.price_scale,
        before.timezone,
        before.clock_offset_minutes,
    )
    current = read_all_candles_without_cut(data_path, "alpha")
    assert current.volume.tolist() == [7, 1]
    again = pin_task_candles(data_path, task.id, inst.holdout_months)
    assert again == pinned
    pins = {item.month: item for item in list_task_candle_files(data_path, task.id)}
    assert pins["2026-01"].version == 1
    assert pins["2026-02"].version == 1


def test_second_made_up_instrument_main_case(source, data_path, instrument):
    beta = instrument.model_copy(
        update={
            "source_folder": "BETA_P",
            "source_symbol": "BETA$P",
            "price_scale": 5,
            "tick_size": 1,
            "timezone": "America/Sao_Paulo",
            "clock_offset_minutes": 60,
            "holdout_months": 1,
        }
    )
    write_window(source, beta)
    import_candles(data_path, source.root, "beta", beta, now=NOW)
    task = create_task(data_path, "search", "strategy", "beta")
    pinned = pin_task_candles(data_path, task.id, beta.holdout_months)
    before = read_task_candles(data_path, task.id)
    assert before.instrument == "beta"
    assert before.price_scale == 5
    assert before.timezone == "America/Sao_Paulo"
    assert before.clock_offset_minutes == 60
    beta_rows = [
        source.row(datetime(2026, 1, 5, 9, 0), volume=9, symbol="BETA$P"),
        source.row(datetime(2026, 2, 15, 9, 0), volume=1, symbol="BETA$P"),
    ]
    source.write(beta, 2026, beta_rows)
    result = import_candles(data_path, source.root, "beta", beta, now=NOW)
    assert result.corrected == 1
    after = read_task_candles(data_path, task.id)
    assert after.candles == before.candles
    assert after.signature == pinned.signature
    current = read_all_candles_without_cut(data_path, "beta")
    assert current.volume.tolist() == [9, 1]
    assert (data_path / "candles/beta/2026-01/v1.parquet").is_file()
    assert (data_path / "candles/beta/2026-01/v2.parquet").is_file()


def test_repeated_imports_including_all_keep_pinned_old_version(
    source, data_path, instrument
):
    inst, task, pinned = setup_pinned(source, data_path, instrument)
    before = read_task_candles(data_path, task.id)
    write_window(source, inst, jan_volume=5)
    first = import_candles(data_path, source.root, "alpha", inst, now=NOW)
    assert first.months_written == ("2026-01",)
    for read_all in (False, True, False):
        result = import_candles(
            data_path, source.root, "alpha", inst, read_all=read_all, now=NOW
        )
        assert result.months_written == ()
        assert (data_path / "candles/alpha/2026-01/v1.parquet").is_file()
        assert (data_path / "candles/alpha/2026-01/v2.parquet").is_file()
        assert read_task_candles(data_path, task.id).candles == before.candles
    write_window(source, inst, jan_volume=9)
    third = import_candles(data_path, source.root, "alpha", inst, now=NOW)
    assert third.corrected == 1
    entries = {entry.month: entry for entry in list_entries(data_path, "alpha")}
    assert entries["2026-01"].version == 3
    assert (data_path / "candles/alpha/2026-01/v1.parquet").is_file()
    assert not (data_path / "candles/alpha/2026-01/v2.parquet").exists()
    assert (data_path / "candles/alpha/2026-01/v3.parquet").is_file()
    after = read_task_candles(data_path, task.id)
    assert after.candles == before.candles
    assert after.signature == pinned.signature


def test_interrupted_import_before_catalog_swap_keeps_pinned_files(
    source, data_path, instrument, monkeypatch
):
    inst, task, pinned = setup_pinned(source, data_path, instrument)
    before = read_task_candles(data_path, task.id)
    write_window(source, inst, jan_volume=5)

    def crash(*args, **kwargs):
        raise RuntimeError("crash")

    with monkeypatch.context() as context:
        context.setattr(importer_module, "replace_months", crash)
        with pytest.raises(RuntimeError):
            import_candles(data_path, source.root, "alpha", inst, now=NOW)
    assert (data_path / "candles/alpha/2026-01/v1.parquet").is_file()
    assert (data_path / "candles/alpha/2026-02/v1.parquet").is_file()
    entries = {entry.month: entry for entry in list_entries(data_path, "alpha")}
    assert entries["2026-01"].version == 1
    assert read_task_candles(data_path, task.id).candles == before.candles
    result = import_candles(data_path, source.root, "alpha", inst, now=NOW)
    assert result.corrected == 1
    assert (data_path / "candles/alpha/2026-01/v1.parquet").is_file()
    assert (data_path / "candles/alpha/2026-01/v2.parquet").is_file()
    after = read_task_candles(data_path, task.id)
    assert after.candles == before.candles
    assert after.signature == pinned.signature


def test_two_tasks_pinning_different_versions_keep_other_file(
    source, data_path, instrument
):
    inst, first, first_pin = setup_pinned(source, data_path, instrument)
    first_before = read_task_candles(data_path, first.id)
    write_window(source, inst, jan_volume=7)
    import_candles(data_path, source.root, "alpha", inst, now=NOW)
    assert (data_path / "candles/alpha/2026-01/v1.parquet").is_file()
    assert (data_path / "candles/alpha/2026-01/v2.parquet").is_file()
    second = create_task(data_path, "search", "strategy", "alpha")
    second_pin = pin_task_candles(data_path, second.id, inst.holdout_months)
    assert second_pin.signature != first_pin.signature
    second_before = read_task_candles(data_path, second.id)
    assert second_before.candles != first_before.candles
    pins_second = {
        item.month: item for item in list_task_candle_files(data_path, second.id)
    }
    assert pins_second["2026-01"].version == 2
    assert delete_task(data_path, first.id) is True
    result = import_candles(data_path, source.root, "alpha", inst, now=NOW)
    assert result.months_written == ()
    assert not (data_path / "candles/alpha/2026-01/v1.parquet").exists()
    assert (data_path / "candles/alpha/2026-01/v2.parquet").is_file()
    assert read_task_candles(data_path, second.id).candles == second_before.candles
    assert read_task_candles(data_path, second.id).signature == second_pin.signature


def test_new_version_never_reuses_pinned_version_number_or_path(
    source, data_path, instrument, file_hashes
):
    inst, task, pinned = setup_pinned(source, data_path, instrument)
    before_hashes = file_hashes(data_path / "candles")
    before = read_task_candles(data_path, task.id)
    delete_instrument(data_path, "alpha")
    assert list_entries(data_path, "alpha") == []
    import_candles(data_path, source.root, "alpha", inst, now=NOW)
    entries = {entry.month: entry for entry in list_entries(data_path, "alpha")}
    assert entries["2026-01"].version == 2
    assert entries["2026-02"].version == 2
    assert (data_path / "candles/alpha/2026-01/v2.parquet").is_file()
    assert (data_path / "candles/alpha/2026-02/v2.parquet").is_file()
    after = read_task_candles(data_path, task.id)
    assert after.candles == before.candles
    assert after.signature == pinned.signature
    current = file_hashes(data_path / "candles")
    for relative in (
        "alpha/2026-01/v1.parquet",
        "alpha/2026-02/v1.parquet",
    ):
        assert current[relative] == before_hashes[relative]


def test_pinned_cut_holds_after_import_adds_newer_days(source, data_path, instrument):
    inst, task, pinned = setup_pinned(source, data_path, instrument)
    before = read_task_candles(data_path, task.id)
    assert pinned.cut == datetime(2026, 1, 15)
    write_window(
        source,
        inst,
        extra=[source.row(datetime(2026, 3, 10, 9, 0), volume=4)],
    )
    result = import_candles(data_path, source.root, "alpha", inst, now=NOW)
    assert result.months_written == ("2026-03",)
    entries = {entry.month: entry for entry in list_entries(data_path, "alpha")}
    assert entries["2026-03"].version == 1
    fresh_cut = holdout_cut_for(data_path, "alpha", inst.holdout_months)
    assert fresh_cut == datetime(2026, 2, 10)
    after = read_task_candles(data_path, task.id)
    assert after.cut == before.cut == pinned.cut == datetime(2026, 1, 15)
    assert after.candles == before.candles
