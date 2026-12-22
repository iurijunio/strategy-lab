import numpy as np


def points_level(points, price_scale):
    if points == 0:
        return 0
    return int(points) * int(price_scale)


def percent_level(open_, percent, tick):
    values = np.asarray(open_, dtype=np.float64)
    if not percent:
        return np.zeros(values.shape, dtype=np.int64)
    raw = np.rint(values * float(percent) / 100.0)
    return (np.ceil(raw / tick) * tick).astype(np.int64)


def target_level(stop, multiple, tick):
    values = np.asarray(stop, dtype=np.float64)
    return (np.rint(values * float(multiple) / tick) * tick).astype(np.int64)
