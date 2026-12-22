from datetime import date, datetime

import numpy as np


def split_nulls(array: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    if isinstance(array, np.ma.MaskedArray):
        data = np.ma.getdata(array)
        mask = np.ma.getmaskarray(array).copy()
        if data.dtype.kind == "M":
            mask |= np.isnat(data)
        elif data.dtype == object:
            mask |= np.fromiter(
                (value is None for value in data), dtype=bool, count=len(data)
            )
        return data, mask
    if array.dtype.kind == "M":
        return array, np.isnat(array)
    if array.dtype == object:
        mask = np.fromiter(
            (value is None for value in array), dtype=bool, count=len(array)
        )
        return array, mask
    return array, np.zeros(array.shape[0], dtype=bool)


def to_micros(value: date | datetime) -> np.datetime64:
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            raise ValueError("cutoff must be timezone-naive")
        return np.datetime64(value, "us")
    if isinstance(value, date):
        return np.datetime64(value, "us")
    raise TypeError("cutoff must be a date or datetime")
