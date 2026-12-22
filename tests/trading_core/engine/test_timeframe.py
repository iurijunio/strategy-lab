import numpy as np
import pytest

from trading_core.contracts.errors import ContractError
from trading_core.engine.timeframe import place_signals, resample


def ts_at(*values):
    return np.array(values, dtype="datetime64[us]")


def empty_arrays():
    return (
        np.array([], dtype="datetime64[us]"),
        np.array([], dtype=np.int64),
        np.array([], dtype=np.int64),
        np.array([], dtype=np.int64),
        np.array([], dtype=np.int64),
        np.array([], dtype=np.int64),
    )


def test_m7_session_starting_outside_bucket_multiple():
    ts = np.datetime64("2026-03-02T09:00", "us") + np.arange(10).astype(
        "timedelta64[m]"
    )
    open_ = np.array([100, 101, 102, 103, 104, 105, 106, 107, 108, 109], dtype=np.int64)
    high = np.array([110, 109, 112, 111, 108, 115, 106, 109, 110, 111], dtype=np.int64)
    low = np.array([90, 95, 88, 92, 91, 89, 100, 101, 102, 103], dtype=np.int64)
    close = np.array([101, 102, 103, 104, 105, 106, 107, 108, 109, 110], dtype=np.int64)
    volume = np.array([1, 2, 3, 4, 5, 6, 10, 20, 30, 40], dtype=np.int64)
    grouped, last = resample(ts, open_, high, low, close, volume, 7)
    assert set(grouped) == {"ts", "open", "high", "low", "close", "volume"}
    assert grouped["ts"].dtype == ts.dtype
    assert len(grouped["ts"]) == 2
    assert grouped["ts"].tolist() == [ts[5], ts[9]]
    assert grouped["open"].tolist() == [100, 106]
    assert grouped["high"].tolist() == [115, 111]
    assert grouped["low"].tolist() == [88, 100]
    assert grouped["close"].tolist() == [106, 110]
    assert grouped["volume"].tolist() == [21, 100]
    assert last.tolist() == [5, 9]
    assert last.dtype == np.int64


def test_missing_minutes_keep_partial_candles_and_skip_empty_buckets():
    ts = ts_at(
        "2026-03-02T09:01",
        "2026-03-02T09:02",
        "2026-03-02T09:04",
        "2026-03-02T09:12",
    )
    open_ = np.array([10, 11, 12, 13], dtype=np.int64)
    high = np.array([15, 14, 16, 17], dtype=np.int64)
    low = np.array([9, 8, 7, 6], dtype=np.int64)
    close = np.array([11, 12, 13, 14], dtype=np.int64)
    volume = np.array([1, 2, 3, 4], dtype=np.int64)
    grouped, last = resample(ts, open_, high, low, close, volume, 5)
    assert len(grouped["ts"]) == 2
    assert grouped["ts"].tolist() == [ts[2], ts[3]]
    assert grouped["open"].tolist() == [10, 13]
    assert grouped["high"].tolist() == [16, 17]
    assert grouped["low"].tolist() == [7, 6]
    assert grouped["close"].tolist() == [13, 14]
    assert grouped["volume"].tolist() == [6, 4]
    assert last.tolist() == [2, 3]


def test_day_change_with_same_bucket_number_stays_separate():
    ts = ts_at("2026-03-02T23:59", "2026-03-03T00:00")
    open_ = np.array([10, 20], dtype=np.int64)
    high = np.array([11, 21], dtype=np.int64)
    low = np.array([9, 19], dtype=np.int64)
    close = np.array([10, 20], dtype=np.int64)
    volume = np.array([100, 200], dtype=np.int64)
    grouped, last = resample(ts, open_, high, low, close, volume, 1440)
    assert len(grouped["ts"]) == 2
    assert grouped["ts"].tolist() == [ts[0], ts[1]]
    assert grouped["open"].tolist() == [10, 20]
    assert grouped["volume"].tolist() == [100, 200]
    assert last.tolist() == [0, 1]


def test_adjacent_days_with_large_bucket_index_stay_separate():
    ts = ts_at("2026-03-02T23:59", "2026-03-03T22:19")
    open_ = np.array([10, 20], dtype=np.int64)
    high = np.array([11, 21], dtype=np.int64)
    low = np.array([9, 19], dtype=np.int64)
    close = np.array([10, 20], dtype=np.int64)
    volume = np.array([100, 200], dtype=np.int64)
    grouped, last = resample(ts, open_, high, low, close, volume, 1)
    assert len(grouped["ts"]) == 2
    assert grouped["ts"].tolist() == [ts[0], ts[1]]
    assert grouped["open"].tolist() == [10, 20]
    assert grouped["volume"].tolist() == [100, 200]
    assert last.tolist() == [0, 1]


def test_m1_is_identity_and_signals_stay_on_their_minute():
    ts = ts_at(
        "2026-03-02T09:00",
        "2026-03-02T09:01",
        "2026-03-02T09:03",
        "2026-03-02T09:04",
    )
    open_ = np.array([10, 11, 12, 13], dtype=np.int64)
    high = np.array([12, 13, 14, 15], dtype=np.int64)
    low = np.array([8, 9, 10, 11], dtype=np.int64)
    close = np.array([11, 12, 13, 14], dtype=np.int64)
    volume = np.array([5, 6, 7, 8], dtype=np.int64)
    grouped, last = resample(ts, open_, high, low, close, volume, 1)
    assert grouped["ts"].tolist() == ts.tolist()
    assert grouped["open"].tolist() == open_.tolist()
    assert grouped["high"].tolist() == high.tolist()
    assert grouped["low"].tolist() == low.tolist()
    assert grouped["close"].tolist() == close.tolist()
    assert grouped["volume"].tolist() == volume.tolist()
    assert last.tolist() == [0, 1, 2, 3]
    signal = np.array([False, True, False, True], dtype=np.bool_)
    placed = place_signals(signal, last, len(ts))
    assert placed.tolist() == signal.tolist()


def test_signals_are_placed_on_last_m1_of_each_timeframe_candle():
    ts = np.datetime64("2026-03-02T09:00", "us") + np.arange(6).astype("timedelta64[m]")
    values = np.arange(6, dtype=np.int64)
    grouped, last = resample(
        ts,
        values,
        values + 1,
        values - 1,
        values,
        values + 10,
        3,
    )
    assert last.tolist() == [2, 5]
    signal = np.array([True, False], dtype=np.bool_)
    placed = place_signals(signal, last, 6)
    assert placed.dtype == np.bool_
    assert placed.tolist() == [False, False, True, False, False, False]


def test_empty_input_returns_empty_output_for_every_minutes():
    arrays = empty_arrays()
    for minutes in range(1, 1441):
        grouped, last = resample(*arrays, minutes)
        assert grouped["ts"].shape == (0,)
        assert grouped["ts"].dtype == np.dtype("datetime64[us]")
        for name in ("open", "high", "low", "close", "volume"):
            assert grouped[name].shape == (0,)
            assert grouped[name].dtype == np.int64
        assert last.shape == (0,)
        assert last.dtype == np.int64
    placed = place_signals(
        np.array([], dtype=np.bool_),
        np.array([], dtype=np.int64),
        0,
    )
    assert placed.shape == (0,)
    assert placed.dtype == np.bool_


@pytest.mark.parametrize(
    "minutes,reason",
    [
        (0, "out_of_range"),
        (-1, "out_of_range"),
        (1441, "out_of_range"),
        (True, "boolean_value"),
        (False, "boolean_value"),
        (7.0, "not_integer"),
        ("7", "wrong_type"),
        (None, "wrong_type"),
    ],
)
def test_unknown_or_out_of_range_minutes_refused(minutes, reason):
    with pytest.raises(ContractError) as exc:
        resample(*empty_arrays(), minutes)
    assert exc.value.reason == reason
    assert exc.value.field == "minutes"
