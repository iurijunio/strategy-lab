from dataclasses import dataclass

import numpy as np

from trading_core.contracts.errors import ContractError
from trading_core.engine import regions_kernel
from trading_core.engine.regions_grid import (
    RegionGrid,
    _check_minute,
    _check_weekdays,
    prepare_grid,
)
from trading_core.engine.regions_inputs import (
    RegionMarket,
    market_from_rules,
    normalize_trades,
    trade_arrays,
)


@dataclass(frozen=True, slots=True)
class RegionResults:
    pair_end: np.ndarray
    pair_close: np.ndarray
    weekdays: tuple[int, ...]
    groups: tuple[tuple[int, ...], ...]
    trades: np.ndarray
    net: np.ndarray
    drawdown: np.ndarray
    fr: np.ndarray
    computed: np.ndarray
    weekday_trades: np.ndarray
    weekday_net: np.ndarray


def evaluate_regions(
    grid: RegionGrid,
    market: RegionMarket,
    entry_i,
    exit_i,
    side,
    entry_px,
    exit_px,
    min_trades=0,
) -> RegionResults:
    n_bars = grid.minute.shape[0]
    entry_i, exit_i, side, entry_px, exit_px, minimum = normalize_trades(
        entry_i, exit_i, side, entry_px, exit_px, min_trades, n_bars
    )
    pair_count = grid.pair_end.size
    group_count = len(grid.groups)
    day_count = len(grid.trading_days)
    out_trades = np.empty((pair_count, group_count), dtype=np.int64)
    out_net = np.empty((pair_count, group_count), dtype=np.float64)
    out_drawdown = np.empty((pair_count, group_count), dtype=np.float64)
    out_fr = np.empty((pair_count, group_count), dtype=np.float64)
    out_computed = np.empty((pair_count, group_count), dtype=np.bool_)
    out_weekday_trades = np.empty((pair_count, day_count), dtype=np.int64)
    out_weekday_net = np.empty((pair_count, day_count), dtype=np.float64)
    regions_kernel.evaluate(
        entry_i,
        exit_i,
        side,
        entry_px,
        exit_px,
        grid.minute,
        grid.weekday,
        grid.day_of_bar,
        grid.close,
        grid.close_bars,
        grid.start,
        grid.step,
        grid.end_count,
        grid.close_count,
        grid.group_masks,
        grid.weekday_slot,
        grid.slot_offsets,
        grid.slot_groups,
        day_count,
        market.price_scale,
        market.point_value,
        market.brokerage,
        market.fees,
        market.slippage,
        market.contracts,
        market.tick_money,
        minimum,
        out_trades,
        out_net,
        out_drawdown,
        out_fr,
        out_computed,
        out_weekday_trades,
        out_weekday_net,
    )
    return RegionResults(
        pair_end=grid.pair_end.copy(),
        pair_close=grid.pair_close.copy(),
        weekdays=grid.trading_days,
        groups=grid.groups,
        trades=out_trades,
        net=out_net,
        drawdown=out_drawdown,
        fr=out_fr,
        computed=out_computed,
        weekday_trades=out_weekday_trades,
        weekday_net=out_weekday_net,
    )


def evaluate_trades(grid, market, trades, min_trades=0) -> RegionResults:
    arrays = trade_arrays(grid, trades, market)
    return evaluate_regions(
        grid, market, arrays[0], arrays[1], arrays[2], arrays[3], arrays[4], min_trades
    )


def _selection(grid, end, close, weekdays):
    end_value = _check_minute(end, "end")
    close_value = _check_minute(close, "close")
    end_diff = end_value - grid.start
    close_diff = close_value - grid.start
    if end_diff <= 0 or end_diff % grid.step != 0:
        raise ContractError(
            "unknown_region", "end is not on the region grid", field="end"
        )
    end_index = end_diff // grid.step
    if end_index < 1 or end_index > grid.end_count:
        raise ContractError(
            "unknown_region", "end is not on the region grid", field="end"
        )
    if close_diff < 0 or close_diff % grid.step != 0:
        raise ContractError(
            "unknown_region", "close is not on the region grid", field="close"
        )
    close_index = close_diff // grid.step
    if close_index < end_index or close_index > grid.close_count:
        raise ContractError(
            "unknown_region",
            "close must be on the region grid and not before end",
            field="close",
        )
    days = _check_weekdays(weekdays, "weekdays")
    mask = 0
    for day in days:
        slot = int(grid.weekday_slot[day])
        if slot < 0:
            raise ContractError(
                "unknown_weekday",
                "weekday is not a trading day",
                field="weekdays",
            )
        mask |= 1 << slot
    return close_index, end_value, mask


def region_trade_nets(
    grid,
    market,
    entry_i,
    exit_i,
    side,
    entry_px,
    exit_px,
    *,
    end,
    close,
    weekdays,
):
    n_bars = grid.minute.shape[0]
    entry_i, exit_i, side, entry_px, exit_px, _ = normalize_trades(
        entry_i, exit_i, side, entry_px, exit_px, 0, n_bars
    )
    close_index, end_value, mask = _selection(grid, end, close, weekdays)
    out_net = np.empty(entry_i.shape[0], dtype=np.float64)
    out_day = np.empty(entry_i.shape[0], dtype=np.int64)
    count = regions_kernel.select(
        entry_i,
        exit_i,
        side,
        entry_px,
        exit_px,
        grid.minute,
        grid.weekday,
        grid.day_of_bar,
        grid.close,
        grid.close_bars,
        grid.day_ids,
        close_index,
        end_value,
        mask,
        grid.weekday_slot,
        market.price_scale,
        market.point_value,
        market.brokerage,
        market.fees,
        market.slippage,
        market.contracts,
        out_net,
        out_day,
    )
    return out_net[:count].copy(), out_day[:count].copy()


def region_trade_nets_from_trades(grid, market, trades, *, end, close, weekdays):
    arrays = trade_arrays(grid, trades, market)
    return region_trade_nets(
        grid,
        market,
        arrays[0],
        arrays[1],
        arrays[2],
        arrays[3],
        arrays[4],
        end=end,
        close=close,
        weekdays=weekdays,
    )
