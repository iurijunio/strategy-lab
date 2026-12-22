from dataclasses import dataclass

import numpy as np

from trading_core.engine.run import Signals


@dataclass(frozen=True, slots=True)
class SignalSet:
    entry_long: np.ndarray
    entry_short: np.ndarray
    exit_long: np.ndarray | None = None
    exit_short: np.ndarray | None = None


@dataclass(frozen=True, slots=True)
class FastTrades:
    entry_i: np.ndarray
    exit_i: np.ndarray
    side: np.ndarray
    entry_px: np.ndarray
    exit_px: np.ndarray
    overflow: bool


@dataclass(frozen=True, slots=True)
class FastMarket:
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    day_id: np.ndarray
    minute: np.ndarray
    weekday: np.ndarray
    day_ok: np.ndarray
    is_close: np.ndarray


@dataclass(frozen=True, slots=True)
class FastCandidates:
    long_entry: np.ndarray
    short_entry: np.ndarray
    entry_bars: np.ndarray


@dataclass(frozen=True, slots=True)
class FastPlan:
    long_entry: np.ndarray
    short_entry: np.ndarray
    entry_bars: np.ndarray
    exit_long: np.ndarray
    exit_short: np.ndarray
    stop_levels: np.ndarray
    target_levels: np.ndarray
    reverse: bool
    slippage: int
    capacity: int


def _indices(values):
    if values is None:
        return None
    return np.ascontiguousarray(
        np.flatnonzero(np.asarray(values, dtype=np.bool_)), dtype=np.int64
    )


def to_signal_set(signals):
    if isinstance(signals, SignalSet):
        return signals
    if not isinstance(signals, Signals):
        raise TypeError("signals must be Signals or SignalSet")
    return SignalSet(
        entry_long=_indices(signals.entry_long),
        entry_short=_indices(signals.entry_short),
        exit_long=_indices(signals.exit_long),
        exit_short=_indices(signals.exit_short),
    )
