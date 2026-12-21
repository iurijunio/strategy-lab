from dataclasses import dataclass
from typing import Iterable

import numpy as np

FIELDS = ("ts", "open", "high", "low", "close", "volume")

DTYPES = {
    "ts": np.dtype("datetime64[us]"),
    "open": np.dtype("int64"),
    "high": np.dtype("int64"),
    "low": np.dtype("int64"),
    "close": np.dtype("int64"),
    "volume": np.dtype("int64"),
}


@dataclass(frozen=True, slots=True, eq=False)
class Candles:
    ts: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray

    def __post_init__(self) -> None:
        length = None
        for name in FIELDS:
            array = getattr(self, name)
            if not isinstance(array, np.ndarray):
                raise ValueError(f"{name} must be a numpy array")
            if array.ndim != 1:
                raise ValueError(f"{name} must be one-dimensional")
            if array.dtype != DTYPES[name]:
                raise ValueError(f"{name} must have dtype {DTYPES[name]}")
            if length is None:
                length = array.shape[0]
            elif array.shape[0] != length:
                raise ValueError("all arrays must have the same length")

    def __len__(self) -> int:
        return self.ts.shape[0]

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Candles):
            return NotImplemented
        return all(
            np.array_equal(getattr(self, name), getattr(other, name)) for name in FIELDS
        )

    def concat(self, *others: "Candles") -> "Candles":
        parts = [self, *others]
        return Candles(
            **{
                name: np.concatenate([getattr(part, name) for part in parts])
                for name in FIELDS
            }
        )

    def select(self, mask: np.ndarray) -> "Candles":
        return Candles(**{name: getattr(self, name)[mask] for name in FIELDS})

    def split_by_month(self) -> dict[str, "Candles"]:
        if len(self) == 0:
            return {}
        months = self.ts.astype("datetime64[M]")
        labels = np.datetime_as_string(months, unit="M")
        return {key: self.select(labels == key) for key in sorted(set(labels.tolist()))}


def empty_candles() -> Candles:
    return Candles(**{name: np.array([], dtype=DTYPES[name]) for name in FIELDS})


def concatenate(parts: Iterable[Candles]) -> Candles:
    items = list(parts)
    if not items:
        return empty_candles()
    return items[0].concat(*items[1:])
