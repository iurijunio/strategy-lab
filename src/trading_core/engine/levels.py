from decimal import Decimal

import numpy as np

from trading_core.contracts.errors import ContractError

INT64_MIN = -(1 << 63)
INT64_MAX = (1 << 63) - 1
_LIMIT = float(1 << 63)


def check_int64(value: int, field: str) -> int:
    if value < INT64_MIN or value > INT64_MAX:
        raise ContractError(
            "out_of_range", "value must fit in a signed 64-bit integer", field=field
        )
    return value


def check_product(left: int, right: int, field: str) -> int:
    return check_int64(int(left) * int(right), field)


def points_level(points, price_scale):
    if points == 0:
        return 0
    stored = Decimal(str(points)) * int(price_scale)
    if stored != stored.to_integral_value():
        raise ContractError(
            "stop_not_on_tick",
            "stop_points must be a whole number of stored price units",
            field="stop_points",
        )
    return check_int64(int(stored), "stop_points")


def _checked_levels(levels, field):
    if not bool(np.all(np.isfinite(levels))):
        raise ContractError(
            "out_of_range", f"{field} must produce finite int64 levels", field=field
        )
    if bool(np.any(levels < -_LIMIT)) or bool(np.any(levels >= _LIMIT)):
        raise ContractError(
            "out_of_range", f"{field} must produce int64 levels", field=field
        )
    return levels.astype(np.int64)


def percent_level(open_, percent, tick):
    values = np.asarray(open_, dtype=np.float64)
    if not percent:
        return np.zeros(values.shape, dtype=np.int64)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        raw = np.rint(values * float(percent) / 100.0)
        levels = np.ceil(raw / tick) * tick
    return _checked_levels(levels, "stop_percent")


def target_level(stop, multiple, tick):
    values = np.asarray(stop, dtype=np.float64)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        levels = np.rint(values * float(multiple) / tick) * tick
    return _checked_levels(levels, "target_multiple")
