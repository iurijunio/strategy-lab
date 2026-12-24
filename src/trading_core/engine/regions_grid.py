from dataclasses import dataclass
from itertools import combinations

import numpy as np

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import check_number
from trading_core.engine.timeframe import DAY_MINUTES, check_sorted_ts


@dataclass(frozen=True, slots=True)
class RegionGrid:
    ts: np.ndarray
    minute: np.ndarray
    weekday: np.ndarray
    day_of_bar: np.ndarray
    close: np.ndarray
    day_ids: np.ndarray
    close_bars: np.ndarray
    start: int
    step: int
    end_count: int
    close_count: int
    ends: np.ndarray
    pair_end: np.ndarray
    pair_close: np.ndarray
    trading_days: tuple[int, ...]
    min_weekdays: int
    groups: tuple[tuple[int, ...], ...]
    group_masks: np.ndarray
    weekday_slot: np.ndarray
    slot_offsets: np.ndarray
    slot_groups: np.ndarray

    def __post_init__(self):
        for name in ("pair_end", "pair_close"):
            view = getattr(self, name).view()
            view.flags.writeable = False
            object.__setattr__(self, name, view)


@dataclass(frozen=True, slots=True)
class RegionBars:
    ts: np.ndarray
    minute: np.ndarray
    weekday: np.ndarray
    day_of_bar: np.ndarray
    close: np.ndarray
    day_ids: np.ndarray
    day_ends: np.ndarray
    total_minutes: np.ndarray


def _check_minute(value: object, field: str) -> int:
    check_number(value, "int", field)
    if value < 0 or value >= DAY_MINUTES:
        raise ContractError(
            "out_of_range",
            f"must be between 0 and {DAY_MINUTES - 1}",
            field=field,
        )
    return int(value)


def _check_weekdays(value: object, field: str) -> tuple[int, ...]:
    if isinstance(value, (str, bytes)):
        raise ContractError(
            "wrong_type",
            "weekdays must be a sequence of integers",
            field=field,
        )
    try:
        items = tuple(value)
    except TypeError:
        raise ContractError(
            "wrong_type",
            "weekdays must be a sequence of integers",
            field=field,
        ) from None
    if not items:
        raise ContractError("empty_weekdays", "weekdays must not be empty", field=field)
    seen = set()
    days = []
    for item in items:
        check_number(item, "int", field)
        if item < 1 or item > 7:
            raise ContractError(
                "out_of_range", "weekday must be between 1 and 7", field=field
            )
        if item in seen:
            raise ContractError(
                "duplicate_weekday", "weekdays must not repeat", field=field
            )
        seen.add(item)
        days.append(int(item))
    return tuple(sorted(days))


def _check_grid(start, last_entry_time, forced_close_time, step):
    start = _check_minute(start, "start")
    last_entry_time = _check_minute(last_entry_time, "last_entry_time")
    forced_close_time = _check_minute(forced_close_time, "forced_close_time")
    check_number(step, "int", "step")
    if step < 1:
        raise ContractError("out_of_range", "must be at least 1", field="step")
    if last_entry_time < start + step:
        raise ContractError(
            "end_before_start",
            "last_entry_time must be at least start plus step",
            field="last_entry_time",
        )
    if (last_entry_time - start) % step != 0:
        raise ContractError(
            "invalid_grid",
            "last_entry_time must align with start and step",
            field="last_entry_time",
        )
    if forced_close_time < last_entry_time:
        raise ContractError(
            "close_before_end",
            "forced_close_time must not be before last_entry_time",
            field="forced_close_time",
        )
    if (forced_close_time - start) % step != 0:
        raise ContractError(
            "invalid_grid",
            "forced_close_time must align with start and step",
            field="forced_close_time",
        )
    return start, last_entry_time, forced_close_time, int(step)


def prepare_bars(ts, close):
    ts_arr = np.asarray(ts)
    close_arr = np.asarray(close)
    if ts_arr.ndim != 1:
        raise ContractError(
            "not_1d", "timestamps must be one-dimensional", field="bars"
        )
    if close_arr.ndim != 1 or close_arr.shape[0] != ts_arr.shape[0]:
        raise ContractError(
            "wrong_length",
            "timestamps and close must have the same length",
            field="bars",
        )
    if ts_arr.size and ts_arr.dtype.kind != "M":
        raise ContractError("wrong_type", "timestamps must be datetime64", field="bars")
    check_sorted_ts(ts_arr)
    ts_us = np.ascontiguousarray(ts_arr.astype("datetime64[us]", copy=False))
    close_values = np.ascontiguousarray(close_arr.astype(np.int64, copy=False))
    day_numbers = ts_us.astype("datetime64[D]").astype(np.int64)
    minute = np.ascontiguousarray(
        (ts_us.astype("datetime64[m]").astype(np.int64)) % DAY_MINUTES
    )
    weekday = np.ascontiguousarray(((day_numbers + 3) % 7) + 1)
    if ts_us.size:
        changes = np.empty(ts_us.size, dtype=np.bool_)
        changes[0] = True
        changes[1:] = day_numbers[1:] != day_numbers[:-1]
        day_of_bar = np.ascontiguousarray(np.cumsum(changes, dtype=np.int64) - 1)
        starts = np.flatnonzero(changes)
        day_ids = np.ascontiguousarray(day_numbers[starts])
        day_ends = np.append(starts[1:], ts_us.size).astype(np.int64)
    else:
        day_of_bar = np.empty(0, dtype=np.int64)
        day_ids = np.empty(0, dtype=np.int64)
        day_ends = np.empty(0, dtype=np.int64)
    return RegionBars(
        ts=ts_us,
        minute=minute,
        weekday=weekday,
        day_of_bar=day_of_bar,
        close=close_values,
        day_ids=day_ids,
        day_ends=day_ends,
        total_minutes=day_numbers * DAY_MINUTES + minute,
    )


def prepare_grid(
    ts,
    close,
    *,
    start,
    last_entry_time,
    forced_close_time,
    step,
    trading_days,
    min_weekdays,
    bars=None,
) -> RegionGrid:
    if bars is None:
        bars = prepare_bars(ts, close)
    else:
        if ts is not bars.ts and not np.array_equal(ts, bars.ts):
            raise ContractError(
                "bars_mismatch",
                "timestamps must match the prepared bars",
                field="bars",
            )
        if close is not bars.close and not np.array_equal(close, bars.close):
            raise ContractError(
                "bars_mismatch",
                "close must match the prepared bars",
                field="bars",
            )
    start, last_entry_time, forced_close_time, step = _check_grid(
        start, last_entry_time, forced_close_time, step
    )
    days = _check_weekdays(trading_days, "trading_days")
    check_number(min_weekdays, "int", "min_weekdays")
    if min_weekdays < 1 or min_weekdays > len(days):
        raise ContractError(
            "out_of_range",
            "min_weekdays must be between 1 and the number of trading days",
            field="min_weekdays",
        )
    end_count = (last_entry_time - start) // step
    close_count = (forced_close_time - start) // step
    close_bars = np.empty((bars.day_ids.size, close_count + 1), dtype=np.int64)
    for close_index in range(close_count + 1):
        close_time = start + close_index * step
        keys = bars.day_ids * DAY_MINUTES + close_time
        positions = np.searchsorted(bars.total_minutes, keys, side="left")
        valid = positions < bars.day_ends
        close_bars[:, close_index] = np.where(valid, positions, bars.day_ends - 1)
    ends = start + step * np.arange(1, end_count + 1, dtype=np.int64)
    pair_e = []
    pair_c = []
    for end_index in range(1, end_count + 1):
        for close_index in range(end_index, close_count + 1):
            pair_e.append(end_index)
            pair_c.append(close_index)
    pair_e_arr = np.asarray(pair_e, dtype=np.int64)
    pair_c_arr = np.asarray(pair_c, dtype=np.int64)
    groups = tuple(
        tuple(group)
        for size in range(min_weekdays, len(days) + 1)
        for group in combinations(days, size)
    )
    weekday_slot = np.full(8, -1, dtype=np.int64)
    for slot, day in enumerate(days):
        weekday_slot[day] = slot
    group_masks = np.empty(len(groups), dtype=np.int64)
    for index, group in enumerate(groups):
        mask = 0
        for day in group:
            mask |= 1 << int(weekday_slot[day])
        group_masks[index] = mask
    slot_lists = [[] for _ in days]
    for index, group in enumerate(groups):
        for day in group:
            slot_lists[int(weekday_slot[day])].append(index)
    slot_offsets = np.zeros(len(days) + 1, dtype=np.int64)
    for slot in range(len(days)):
        slot_offsets[slot + 1] = slot_offsets[slot] + len(slot_lists[slot])
    slot_groups = np.asarray(
        [item for group in slot_lists for item in group], dtype=np.int64
    )
    return RegionGrid(
        ts=bars.ts,
        minute=bars.minute,
        weekday=bars.weekday,
        day_of_bar=bars.day_of_bar,
        close=bars.close,
        day_ids=bars.day_ids,
        close_bars=close_bars,
        start=start,
        step=step,
        end_count=end_count,
        close_count=close_count,
        ends=ends,
        pair_end=start + step * pair_e_arr,
        pair_close=start + step * pair_c_arr,
        trading_days=days,
        min_weekdays=int(min_weekdays),
        groups=groups,
        group_masks=group_masks,
        weekday_slot=weekday_slot,
        slot_offsets=slot_offsets,
        slot_groups=slot_groups,
    )
