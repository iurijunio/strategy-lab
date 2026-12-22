from dataclasses import FrozenInstanceError

import numpy as np
import pytest

from trading_core.candles.model import Candles, concatenate

TS = ["2026-01-02T09:00:00", "2026-01-02T09:01:00", "2026-02-01T09:00:00"]


def test_length_and_equality_by_content(make_candles):
    candles = make_candles(
        TS, [100, 200, 300], [110, 210, 310], [90, 190, 290], [105, 205, 305], [1, 2, 3]
    )
    same = make_candles(
        TS, [100, 200, 300], [110, 210, 310], [90, 190, 290], [105, 205, 305], [1, 2, 3]
    )
    other = make_candles(
        TS, [100, 201, 300], [110, 210, 310], [90, 190, 290], [105, 205, 305], [1, 2, 3]
    )
    assert len(candles) == 3
    assert candles == same
    assert candles != other
    assert candles != object()


def test_frozen(make_candles):
    candles = make_candles(
        TS, [100, 200, 300], [110, 210, 310], [90, 190, 290], [105, 205, 305], [1, 2, 3]
    )
    with pytest.raises(FrozenInstanceError):
        candles.volume = candles.volume


def test_rejects_unequal_lengths(make_candles):
    with pytest.raises(ValueError):
        make_candles(
            TS, [100, 200], [110, 210, 310], [90, 190, 290], [105, 205, 305], [1, 2, 3]
        )


def test_rejects_wrong_dtypes():
    arrays = {
        "ts": np.array(TS, dtype="datetime64[us]"),
        "open": np.array([1, 2, 3], dtype=np.int32),
        "high": np.array([1, 2, 3], dtype=np.int64),
        "low": np.array([1, 2, 3], dtype=np.int64),
        "close": np.array([1, 2, 3], dtype=np.int64),
        "volume": np.array([1, 2, 3], dtype=np.int64),
    }
    with pytest.raises(ValueError):
        Candles(**arrays)


def test_rejects_non_arrays():
    with pytest.raises(ValueError):
        Candles(
            ts=[np.datetime64("2026-01-02T09:00:00", "us")],
            open=[1],
            high=[1],
            low=[1],
            close=[1],
            volume=[1],
        )


def test_concat_and_concatenate(make_candles):
    first = make_candles(TS[:2], [100, 200], [110, 210], [90, 190], [105, 205], [1, 2])
    second = make_candles(TS[2:], [300], [310], [290], [305], [3])
    expected = make_candles(
        TS, [100, 200, 300], [110, 210, 310], [90, 190, 290], [105, 205, 305], [1, 2, 3]
    )
    assert first.concat(second) == expected
    assert first.concat(second, first) == expected.concat(first)
    assert concatenate([first, second]) == expected
    assert concatenate([first]) == first


def test_split_by_month(make_candles):
    candles = make_candles(
        TS, [100, 200, 300], [110, 210, 310], [90, 190, 290], [105, 205, 305], [1, 2, 3]
    )
    parts = candles.split_by_month()
    assert list(parts) == ["2026-01", "2026-02"]
    assert parts["2026-01"] == make_candles(
        TS[:2], [100, 200], [110, 210], [90, 190], [105, 205], [1, 2]
    )
    assert parts["2026-02"] == make_candles(TS[2:], [300], [310], [290], [305], [3])


def test_split_empty(make_candles):
    candles = make_candles([], [], [], [], [], [])
    assert candles.split_by_month() == {}
    assert len(candles) == 0
