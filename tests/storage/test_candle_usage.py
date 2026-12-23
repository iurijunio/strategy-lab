import pytest

from strategy_lab.errors import SlabError
from strategy_lab.storage.queue.candle_files import (
    is_candle_file_in_use,
    list_task_candle_files,
    pin_candle_files,
)
from strategy_lab.storage.queue.models import CandleFileRef
from strategy_lab.storage.queue.rounds import start_round
from strategy_lab.storage.queue.tasks import change_state, create_task, delete_task

ROUND_KEY = "M1:long:points:stop_multiple:opposite_signal"


def test_pin_list_and_query_candle_files(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    later = CandleFileRef(
        instrument="alpha",
        month="2026-12",
        version=2,
        relative_path="candles/alpha/2026-12/v2.parquet",
        signature="sig2",
    )
    earlier = CandleFileRef(
        instrument="alpha",
        month="2026-11",
        version=1,
        relative_path="candles/alpha/2026-11/v1.parquet",
        signature="sig1",
    )
    pin_candle_files(tmp_path, task.id, [later, earlier])
    assert list_task_candle_files(tmp_path, task.id) == [earlier, later]
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 1) is True
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-12", 2) is True
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 9) is False
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-10", 1) is False
    assert is_candle_file_in_use(tmp_path, "beta", "2026-11", 1) is False
    assert list_task_candle_files(tmp_path, 999) == []


def test_pins_are_immutable_and_batches_roll_back(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    first = CandleFileRef(
        "alpha", "2026-11", 1, "candles/alpha/2026-11/v1.parquet", "sig1"
    )
    pin_candle_files(tmp_path, task.id, [first])
    pin_candle_files(tmp_path, task.id, [first])
    assert list_task_candle_files(tmp_path, task.id) == [first]
    conflicts = (
        CandleFileRef(
            "alpha", "2026-11", 2, "candles/alpha/2026-11/v2.parquet", "sig2"
        ),
        CandleFileRef(
            "alpha", "2026-11", 1, "candles/alpha/2026-11/v1.parquet", "other"
        ),
        CandleFileRef(
            "alpha", "2026-11", 1, "candles/alpha/2026-11/v9.parquet", "sig1"
        ),
    )
    new_month = CandleFileRef(
        "alpha", "2026-12", 1, "candles/alpha/2026-12/v1.parquet", "sig12"
    )
    for conflict in conflicts:
        with pytest.raises(ValueError):
            pin_candle_files(tmp_path, task.id, [new_month, conflict])
        assert list_task_candle_files(tmp_path, task.id) == [first]
        assert is_candle_file_in_use(tmp_path, "alpha", "2026-12", 1) is False
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 1) is True
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 2) is False


def test_pinning_normalises_relative_path_to_forward_slashes(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    file = CandleFileRef(
        "alpha",
        "2026-11",
        1,
        "candles\\alpha\\2026-11\\v1.parquet",
        "sig1",
    )
    pin_candle_files(tmp_path, task.id, [file])
    stored = list_task_candle_files(tmp_path, task.id)
    assert stored == [
        CandleFileRef("alpha", "2026-11", 1, "candles/alpha/2026-11/v1.parquet", "sig1")
    ]
    pin_candle_files(tmp_path, task.id, [stored[0]])
    assert list_task_candle_files(tmp_path, task.id) == stored


def test_pin_missing_task_gives_task_not_found(tmp_path):
    file = CandleFileRef(
        "alpha", "2026-11", 1, "candles/alpha/2026-11/v1.parquet", "sig1"
    )
    with pytest.raises(SlabError) as exc_info:
        pin_candle_files(tmp_path, 999, [file])
    assert exc_info.value.code == "task_not_found"
    assert exc_info.value.hint
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 1) is False


def test_every_task_state_pins_files_until_delete(tmp_path):
    first = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    second = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    file = CandleFileRef(
        "alpha", "2026-11", 1, "candles/alpha/2026-11/v1.parquet", "sig1"
    )
    pin_candle_files(tmp_path, first.id, [file])
    pin_candle_files(tmp_path, second.id, [file])
    start_round(tmp_path, first.id, 1, ROUND_KEY)
    assert change_state(tmp_path, first.id, "queued", "running") is True
    assert change_state(tmp_path, first.id, "running", "done") is True
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 1) is True
    assert delete_task(tmp_path, first.id) is True
    assert list_task_candle_files(tmp_path, first.id) == []
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 1) is True
    assert delete_task(tmp_path, second.id) is True
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 1) is False
