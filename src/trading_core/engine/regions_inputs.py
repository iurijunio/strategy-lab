from dataclasses import dataclass

import numpy as np

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import check_number
from trading_core.contracts.trades import Trades
from trading_core.engine.regions_grid import RegionGrid
from trading_core.instruments.model import Instrument


@dataclass(frozen=True, slots=True)
class RegionMarket:
    price_scale: int
    tick: int
    point_value: float
    brokerage: float
    fees: float
    slippage: int
    contracts: int

    def __post_init__(self) -> None:
        check_number(self.price_scale, "int", "price_scale")
        check_number(self.tick, "int", "tick")
        check_number(self.point_value, "float", "point_value")
        check_number(self.brokerage, "float", "brokerage")
        check_number(self.fees, "float", "fees")
        check_number(self.slippage, "int", "slippage")
        check_number(self.contracts, "int", "contracts")
        if self.price_scale < 1:
            raise ContractError(
                "out_of_range", "must be at least 1", field="price_scale"
            )
        if self.tick < 1:
            raise ContractError("out_of_range", "must be at least 1", field="tick")
        if self.point_value <= 0:
            raise ContractError(
                "out_of_range", "must be greater than zero", field="point_value"
            )
        if self.brokerage < 0:
            raise ContractError(
                "out_of_range", "must be zero or more", field="brokerage"
            )
        if self.fees < 0:
            raise ContractError("out_of_range", "must be zero or more", field="fees")
        if self.slippage < 0:
            raise ContractError(
                "out_of_range", "must be zero or more", field="slippage"
            )
        if self.contracts < 1:
            raise ContractError("out_of_range", "must be at least 1", field="contracts")
        object.__setattr__(self, "point_value", float(self.point_value))
        object.__setattr__(self, "brokerage", float(self.brokerage))
        object.__setattr__(self, "fees", float(self.fees))

    @property
    def tick_money(self) -> float:
        return (
            (float(self.tick) / float(self.price_scale))
            * self.point_value
            * float(self.contracts)
        )


def market_from_rules(instrument: Instrument, rules) -> RegionMarket:
    tick = instrument.tick_in_stored_units
    return RegionMarket(
        price_scale=instrument.price_scale,
        tick=tick,
        point_value=float(instrument.point_value),
        brokerage=float(instrument.brokerage),
        fees=float(instrument.fees),
        slippage=int(rules.slippage_ticks * tick),
        contracts=rules.contracts,
    )


def trade_arrays(grid: RegionGrid, trades: Trades, market=None):
    if trades.overflow:
        raise ContractError(
            "overflow",
            "an overflow pass cannot be used for regions",
            field="overflow",
        )
    if market is not None and trades.contracts.size:
        if bool(np.any(trades.contracts != market.contracts)):
            raise ContractError(
                "contracts_mismatch",
                "trade contracts must match the region market contracts",
                field="contracts",
            )
    entry_ts = np.asarray(trades.entry_ts)
    exit_ts = np.asarray(trades.exit_ts)
    if entry_ts.size and (
        bool(np.any(entry_ts[1:] < entry_ts[:-1]))
        or bool(np.any(exit_ts[1:] < exit_ts[:-1]))
    ):
        raise ContractError(
            "unsorted_trades",
            "trade timestamps must be in chronological order",
            field="trades",
        )

    def indices(values):
        if values.size == 0:
            return np.empty(0, dtype=np.int64)
        if grid.ts.size == 0:
            raise ContractError(
                "unknown_trade_timestamp",
                "trade timestamp does not match a candle",
                field="trades",
            )
        positions = np.searchsorted(grid.ts, values)
        clipped = np.minimum(positions, grid.ts.size - 1)
        valid = (positions < grid.ts.size) & (grid.ts[clipped] == values)
        if not bool(np.all(valid)):
            raise ContractError(
                "unknown_trade_timestamp",
                "trade timestamp does not match a candle",
                field="trades",
            )
        return positions.astype(np.int64)

    return (
        indices(entry_ts),
        indices(exit_ts),
        np.ascontiguousarray(trades.side, dtype=np.int64),
        np.ascontiguousarray(trades.entry_price, dtype=np.int64),
        np.ascontiguousarray(trades.exit_price, dtype=np.int64),
    )


def normalize_trades(entry_i, exit_i, side, entry_px, exit_px, min_trades, n_bars):
    raw = [entry_i, exit_i, side, entry_px, exit_px]
    names = ["entry_i", "exit_i", "side", "entry_px", "exit_px"]
    arrays = []
    for name, value in zip(names, raw):
        array = np.asarray(value)
        if array.ndim != 1:
            raise ContractError(
                "not_1d", "trade arrays must be one-dimensional", field=name
            )
        arrays.append(array)
    length = arrays[0].shape[0]
    for array in arrays[1:]:
        if array.shape[0] != length:
            raise ContractError(
                "unequal_lengths",
                "all trade arrays must have the same length",
                field="trades",
            )
    converted = []
    for name, array in zip(names, arrays):
        if array.size and array.dtype.kind not in "iu":
            raise ContractError(
                "wrong_type", "trade arrays must be integer arrays", field=name
            )
        converted.append(np.ascontiguousarray(array, dtype=np.int64))
    entry_i, exit_i, side, entry_px, exit_px = converted
    check_number(min_trades, "int", "min_trades")
    if min_trades < 0:
        raise ContractError("out_of_range", "must be zero or more", field="min_trades")
    if length:
        if (
            bool(np.any(entry_i < 0))
            or bool(np.any(exit_i < 0))
            or bool(np.any(entry_i >= n_bars))
            or bool(np.any(exit_i >= n_bars))
        ):
            raise ContractError(
                "out_of_range", "trade bar index is out of range", field="trades"
            )
        if bool(np.any(exit_i < entry_i)):
            raise ContractError(
                "invalid_trade",
                "exit bar must not be before entry bar",
                field="trades",
            )
        if bool(np.any(entry_i[1:] < entry_i[:-1])) or bool(
            np.any(exit_i[1:] < exit_i[:-1])
        ):
            raise ContractError(
                "unsorted_trades",
                "trade bar indices must be in chronological order",
                field="trades",
            )
        if bool(np.any((side != 1) & (side != -1))):
            raise ContractError(
                "invalid_side", "trade side must be 1 or -1", field="side"
            )
    return entry_i, exit_i, side, entry_px, exit_px, int(min_trades)
