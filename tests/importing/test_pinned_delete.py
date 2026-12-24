import pytest

from pinned_support import NOW, setup_pinned, write_window
from strategy_lab.errors import SlabError
from strategy_lab.importing import import_candles
from strategy_lab.storage.candles.catalog import list_entries
from strategy_lab.storage.candles.maintenance import delete_candles
from strategy_lab.storage.candles.pins import pin_task_candles, read_task_candles
from strategy_lab.storage.candles.reader import read_all_candles_without_cut
from strategy_lab.storage.queue.tasks import change_state, create_task, delete_task


def move_to_state(data_path, task_id, state):
    if state == "queued":
        return
    if state == "cancelled":
        assert change_state(data_path, task_id, "queued", "cancelled") is True
        return
    assert change_state(data_path, task_id, "queued", "running") is True
    if state == "running":
        return
    if state == "paused":
        assert change_state(data_path, task_id, "running", "paused") is True
        return
    assert change_state(data_path, task_id, "running", state) is True


@pytest.mark.parametrize(
    "state", ["queued", "running", "paused", "done", "failed", "cancelled"]
)
def test_delete_refused_with_pin_in_every_task_state(
    state, source, data_path, instrument, file_hashes
):
    inst, task, pinned = setup_pinned(source, data_path, instrument)
    move_to_state(data_path, task.id, state)
    entries_before = list_entries(data_path, "alpha")
    files_before = file_hashes(data_path / "candles")
    with pytest.raises(SlabError) as caught:
        delete_candles(data_path, "alpha")
    assert caught.value.code == "candles_in_use"
    assert str(task.id) in caught.value.message
    assert "delete" in caught.value.hint.lower()
    assert list_entries(data_path, "alpha") == entries_before
    assert file_hashes(data_path / "candles") == files_before
    assert delete_task(data_path, task.id) is True
    deleted = delete_candles(data_path, "alpha")
    assert deleted.deleted_months == 2


def test_delete_refusal_lists_all_pinning_task_ids_and_release_allows_delete(
    source, data_path, instrument
):
    inst, first, first_pin = setup_pinned(source, data_path, instrument)
    second = create_task(data_path, "search", "strategy", "alpha")
    pin_task_candles(data_path, second.id, inst.holdout_months)
    with pytest.raises(SlabError) as caught:
        delete_candles(data_path, "alpha")
    assert caught.value.code == "candles_in_use"
    assert str(first.id) in caught.value.message
    assert str(second.id) in caught.value.message
    assert delete_task(data_path, first.id) is True
    with pytest.raises(SlabError) as caught:
        delete_candles(data_path, "alpha")
    assert str(first.id) not in caught.value.message
    assert str(second.id) in caught.value.message
    assert delete_task(data_path, second.id) is True
    result = delete_candles(data_path, "alpha")
    assert result.deleted_months == 2
    assert not (data_path / "candles/alpha").exists()


def test_release_by_task_delete_lets_next_import_remove_old_version(
    source, data_path, instrument
):
    inst, task, pinned = setup_pinned(source, data_path, instrument)
    before = read_task_candles(data_path, task.id)
    write_window(source, inst, jan_volume=7)
    import_candles(data_path, source.root, "alpha", inst, now=NOW)
    assert (data_path / "candles/alpha/2026-01/v1.parquet").is_file()
    assert delete_task(data_path, task.id) is True
    result = import_candles(data_path, source.root, "alpha", inst, now=NOW)
    assert result.months_written == ()
    assert not (data_path / "candles/alpha/2026-01/v1.parquet").exists()
    assert (data_path / "candles/alpha/2026-01/v2.parquet").is_file()
    assert read_all_candles_without_cut(data_path, "alpha") != before.candles
