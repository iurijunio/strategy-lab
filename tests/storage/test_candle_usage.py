import pytest

from strategy_lab.errors import SlabError
from strategy_lab.storage.queue.candle_files import (
    is_candle_file_in_use,
    list_task_candle_files,
    pin_candle_files,
    task_ids_pinning_instrument,
)
from strategy_lab.storage.queue.models import CandleFileRef
from strategy_lab.storage.queue.rounds import start_round
from strategy_lab.storage.queue.tasks import change_state, create_task, delete_task

ROUND_KEY = "M1:long:points:stop_multiple:opposite_signal"


def make_ref(
    instrument="alpha",
    month="2026-11",
    version=1,
    relative_path=None,
    signature="sig1",
    **overrides,
):
    values = {
        "instrument": instrument,
        "month": month,
        "version": version,
        "relative_path": (
            f"candles/{instrument}/{month}/v{version}.parquet"
            if relative_path is None
            else relative_path
        ),
        "signature": signature,
        "candle_format_version": 1,
        "candle_count": 5,
        "first_ts": 1000,
        "last_ts": 5000,
        "price_scale": 100,
        "timezone": "America/Sao_Paulo",
        "clock_offset_minutes": -180,
    }
    values.update(overrides)
    return CandleFileRef(**values)


def test_candle_file_ref_requires_all_metadata():
    with pytest.raises(TypeError):
        CandleFileRef(
            "alpha",
            "2026-11",
            1,
            "candles/alpha/2026-11/v1.parquet",
            "sig1",
        )


def test_pin_list_and_query_candle_files(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    later = make_ref("alpha", "2026-12", 2, signature="sig2")
    earlier = make_ref("alpha", "2026-11", 1, signature="sig1")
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
    first = make_ref(signature="sig1")
    pin_candle_files(tmp_path, task.id, [first])
    pin_candle_files(tmp_path, task.id, [first])
    assert list_task_candle_files(tmp_path, task.id) == [first]
    conflicts = (
        make_ref(version=2, signature="sig2"),
        make_ref(version=1, signature="other"),
        make_ref(version=1, relative_path="candles/alpha/2026-11/v9.parquet"),
    )
    new_month = make_ref("alpha", "2026-12", 1, signature="sig12")
    for conflict in conflicts:
        with pytest.raises(ValueError):
            pin_candle_files(tmp_path, task.id, [new_month, conflict])
        assert list_task_candle_files(tmp_path, task.id) == [first]
        assert is_candle_file_in_use(tmp_path, "alpha", "2026-12", 1) is False
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 1) is True
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 2) is False


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("candle_format_version", 2),
        ("candle_count", 6),
        ("first_ts", 1001),
        ("last_ts", 5001),
        ("price_scale", 1),
        ("timezone", "UTC"),
        ("clock_offset_minutes", 0),
    ],
)
def test_pin_rejects_changed_metadata_and_rolls_back(tmp_path, field, value):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    first = make_ref(signature="sig1")
    pin_candle_files(tmp_path, task.id, [first])
    changed = make_ref(signature="sig1", **{field: value})
    new_month = make_ref("alpha", "2026-12", 1, signature="sig12")
    with pytest.raises(ValueError):
        pin_candle_files(tmp_path, task.id, [new_month, changed])
    assert list_task_candle_files(tmp_path, task.id) == [first]
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-12", 1) is False


def test_task_ids_pinning_instrument_is_distinct_and_ordered(tmp_path):
    first = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    second = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    third = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    nov = make_ref("alpha", "2026-11", 1, signature="sig1")
    dec = make_ref("alpha", "2026-12", 1, signature="sig12")
    pin_candle_files(tmp_path, first.id, [nov, dec])
    pin_candle_files(tmp_path, second.id, [nov])
    assert task_ids_pinning_instrument(tmp_path, "alpha") == [first.id, second.id]
    assert task_ids_pinning_instrument(tmp_path, "beta") == []
    assert third.id > second.id


def test_pinning_normalises_relative_path_to_forward_slashes(tmp_path):
    task = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    file = make_ref(relative_path="candles\\alpha\\2026-11\\v1.parquet")
    pin_candle_files(tmp_path, task.id, [file])
    stored = list_task_candle_files(tmp_path, task.id)
    assert stored == [make_ref()]
    pin_candle_files(tmp_path, task.id, [stored[0]])
    assert list_task_candle_files(tmp_path, task.id) == stored


def test_pin_missing_task_gives_task_not_found(tmp_path):
    file = make_ref()
    with pytest.raises(SlabError) as exc_info:
        pin_candle_files(tmp_path, 999, [file])
    assert exc_info.value.code == "task_not_found"
    assert exc_info.value.hint
    assert is_candle_file_in_use(tmp_path, "alpha", "2026-11", 1) is False


def test_every_task_state_pins_files_until_delete(tmp_path):
    first = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    second = create_task(tmp_path, "search", "alpha_strategy", "alpha")
    file = make_ref("alpha", "2026-11", 1, signature="sig1")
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
