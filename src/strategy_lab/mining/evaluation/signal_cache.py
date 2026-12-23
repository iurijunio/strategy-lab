from collections import OrderedDict
from dataclasses import dataclass
import threading

import numpy as np

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import check_number
from trading_core.contracts.values import resolve_values
from trading_core.engine.fast import SignalSet

ENTRY_OVERHEAD = 64


@dataclass(frozen=True, slots=True)
class ResampledCandles:
    timeframe: int
    count: int
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    last: np.ndarray

    def __post_init__(self):
        for name in ("open", "high", "low", "close", "volume", "last"):
            view = getattr(self, name).view()
            view.flags.writeable = False
            object.__setattr__(self, name, view)


def signal_bytes(value: SignalSet) -> int:
    total = ENTRY_OVERHEAD
    for array in (
        value.entry_long,
        value.entry_short,
        value.exit_long,
        value.exit_short,
    ):
        if array is not None:
            total += int(array.nbytes)
    return total


def _place_indices(raw, last, warmup, strategy_name):
    values = np.asarray(raw, dtype=np.bool_)
    if values.shape != last.shape:
        raise ContractError(
            "wrong_return",
            "every signal array must have one value per candle",
            strategy=strategy_name,
            field="signal",
        )
    if last.size and int(last[-1]) > np.iinfo(np.int32).max:
        raise ContractError(
            "out_of_range",
            "signal indices must fit in 32 bits",
            strategy=strategy_name,
            field="signal",
        )
    if warmup > 0:
        values = values.copy()
        values[:warmup] = False
    return np.ascontiguousarray(last[values], dtype=np.int32)


def compute_compact_signals(strategy, resolved, resampled, instrument):
    named = {param.name: value for param, value in zip(strategy.params, resolved)}
    warmup = strategy.warmup(named)
    check_number(warmup, "int", "warmup", strategy.name)
    if warmup < 0:
        raise ContractError(
            "out_of_range",
            "must be zero or more",
            strategy=strategy.name,
            field="warmup",
        )
    if resampled.count == 0:
        empty = np.empty(0, dtype=np.int32)
        if strategy.own_exit:
            return SignalSet(empty, empty.copy(), empty.copy(), empty.copy())
        return SignalSet(empty, empty.copy())
    result = strategy.signal(
        resampled.open,
        resampled.high,
        resampled.low,
        resampled.close,
        resampled.volume,
        instrument.tick_in_stored_units,
        int(instrument.price_scale),
        *resolved,
    )
    if strategy.own_exit:
        if len(result) != 4:
            raise ContractError(
                "wrong_return",
                "signal must return four arrays",
                strategy=strategy.name,
                field="signal",
            )
        exit_long = _place_indices(result[2], resampled.last, warmup, strategy.name)
        exit_short = _place_indices(result[3], resampled.last, warmup, strategy.name)
    else:
        exit_long = None
        exit_short = None
    return SignalSet(
        entry_long=_place_indices(result[0], resampled.last, warmup, strategy.name),
        entry_short=_place_indices(result[1], resampled.last, warmup, strategy.name),
        exit_long=exit_long,
        exit_short=exit_short,
    )


class SignalCache:
    def __init__(self, limit_bytes):
        if type(limit_bytes) is not int or limit_bytes < 0:
            raise ValueError("limit_bytes must be an integer zero or more")
        self._limit = limit_bytes
        self._lock = threading.RLock()
        self._entries = OrderedDict()
        self._total = 0

    @classmethod
    def from_megabytes(cls, megabytes):
        if type(megabytes) is not int or megabytes < 0:
            raise ValueError("megabytes must be an integer zero or more")
        return cls(megabytes * 1024 * 1024)

    @property
    def limit_bytes(self):
        return self._limit

    @property
    def size_bytes(self):
        with self._lock:
            return self._total

    def __len__(self):
        with self._lock:
            return len(self._entries)

    def clear(self):
        with self._lock:
            self._entries.clear()
            self._total = 0

    def get(self, key):
        with self._lock:
            value = self._entries.get(key)
            if value is not None:
                self._entries.move_to_end(key)
            return value

    def put(self, key, value):
        size = signal_bytes(value)
        with self._lock:
            if self._limit <= 0 or size > self._limit:
                return
            old = self._entries.pop(key, None)
            if old is not None:
                self._total -= signal_bytes(old)
            self._entries[key] = value
            self._total += size
            while self._total > self._limit:
                _, evicted = self._entries.popitem(last=False)
                self._total -= signal_bytes(evicted)

    def signals(self, strategy, values, resampled, instrument):
        resolved = resolve_values(strategy, values)
        key = (
            strategy.name,
            bool(strategy.own_exit),
            resampled.timeframe,
            int(instrument.tick_in_stored_units),
            int(instrument.price_scale),
            resolved,
        )
        cached = self.get(key)
        if cached is not None:
            return cached
        computed = compute_compact_signals(strategy, resolved, resampled, instrument)
        self.put(key, computed)
        return computed
