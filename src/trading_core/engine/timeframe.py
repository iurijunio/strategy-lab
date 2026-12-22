import numpy as np

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import check_number

DAY_MINUTES = 1440
DAY_KEY_BASE = 10_000


def _check_minutes(minutes: int) -> None:
    check_number(minutes, "int", "minutes")
    if minutes < 1 or minutes > DAY_MINUTES:
        raise ContractError(
            "out_of_range",
            f"must be between 1 and {DAY_MINUTES}",
            field="minutes",
        )


def check_sorted_ts(ts) -> None:
    values = np.asarray(ts)
    if values.size == 0:
        return
    has_nat = values.dtype.kind in ("M", "m") and bool(np.isnat(values).any())
    ordered = values.size == 1 or bool(np.all(values[1:] > values[:-1]))
    if has_nat or not ordered:
        raise ContractError(
            "unsorted_bars",
            "bar timestamps must be strictly increasing and not NaT",
            field="bars",
        )


def resample(ts, open_, high, low, close, volume, minutes):
    _check_minutes(minutes)
    ts = np.asarray(ts)
    open_ = np.asarray(open_)
    high = np.asarray(high)
    low = np.asarray(low)
    close = np.asarray(close)
    volume = np.asarray(volume)
    count = ts.shape[0]
    if count == 0:
        grouped = {
            "ts": ts.copy(),
            "open": open_.copy(),
            "high": high.copy(),
            "low": low.copy(),
            "close": close.copy(),
            "volume": volume.copy(),
        }
        return grouped, np.empty(0, dtype=np.int64)
    days = ts.astype("datetime64[D]").astype(np.int64)
    minute = ts.astype("datetime64[m]").astype(np.int64) % DAY_MINUTES
    key = days * DAY_KEY_BASE + (minute // minutes)
    starts = np.flatnonzero(np.append(True, key[1:] != key[:-1]))
    ends = np.append(starts[1:] - 1, count - 1).astype(np.int64)
    grouped = {
        "ts": ts[ends],
        "open": open_[starts],
        "high": np.maximum.reduceat(high, starts),
        "low": np.minimum.reduceat(low, starts),
        "close": close[ends],
        "volume": np.add.reduceat(volume, starts),
    }
    return grouped, ends


def place_signals(signal, last_index, length):
    out = np.zeros(length, dtype=np.bool_)
    if length == 0:
        return out
    out[np.asarray(last_index, dtype=np.int64)] = np.asarray(signal, dtype=np.bool_)
    return out
