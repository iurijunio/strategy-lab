from dataclasses import dataclass
from enum import IntEnum
from typing import ClassVar

import numpy as np

from trading_core.contracts.errors import ContractError

SCHEMA_VERSION = 1


class ExitReason(IntEnum):
    STOP = 0
    TARGET = 1
    SIGNAL = 2
    CLOSE_TIME = 3
    LIMIT = 4
    PROTECTION = 5


FIELDS = (
    "entry_ts",
    "exit_ts",
    "side",
    "entry_price",
    "exit_price",
    "contracts",
    "exit_reason",
    "gross",
    "costs",
    "net",
    "ambiguous",
    "group_id",
    "mae",
    "mfe",
    "stop_price",
    "target_price",
)

DTYPES = {
    "entry_ts": np.dtype("datetime64[us]"),
    "exit_ts": np.dtype("datetime64[us]"),
    "side": np.dtype("int8"),
    "entry_price": np.dtype("int64"),
    "exit_price": np.dtype("int64"),
    "contracts": np.dtype("int64"),
    "exit_reason": np.dtype("int8"),
    "gross": np.dtype("float64"),
    "costs": np.dtype("float64"),
    "net": np.dtype("float64"),
    "ambiguous": np.dtype("bool"),
    "group_id": np.dtype("int64"),
    "mae": np.dtype("int64"),
    "mfe": np.dtype("int64"),
    "stop_price": np.dtype("int64"),
    "target_price": np.dtype("int64"),
}


@dataclass(frozen=True, slots=True)
class Trade:
    entry_ts: np.datetime64
    exit_ts: np.datetime64
    side: int
    entry_price: int
    exit_price: int
    contracts: int
    exit_reason: ExitReason
    gross: float
    costs: float
    net: float
    ambiguous: bool
    group_id: int
    mae: int
    mfe: int
    stop_price: int | None
    target_price: int | None


@dataclass(frozen=True, slots=True, eq=False)
class Trades:
    entry_ts: np.ndarray
    exit_ts: np.ndarray
    side: np.ndarray
    entry_price: np.ndarray
    exit_price: np.ndarray
    contracts: np.ndarray
    exit_reason: np.ndarray
    gross: np.ndarray
    costs: np.ndarray
    net: np.ndarray
    ambiguous: np.ndarray
    group_id: np.ndarray
    mae: np.ndarray
    mfe: np.ndarray
    stop_price: np.ndarray
    target_price: np.ndarray
    overflow: bool = False
    schema_version: ClassVar[int] = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if type(self.overflow) is not bool:
            raise ContractError(
                "invalid_overflow",
                "overflow must be a boolean",
                field="overflow",
            )
        length = None
        for name in FIELDS:
            array = getattr(self, name)
            if not isinstance(array, np.ndarray):
                raise ContractError(
                    "not_array",
                    "column must be a numpy array",
                    field=name,
                )
            if array.ndim != 1:
                raise ContractError(
                    "not_1d",
                    "column must be one-dimensional",
                    field=name,
                )
            if array.dtype != DTYPES[name]:
                raise ContractError(
                    "wrong_dtype",
                    f"column must have dtype {DTYPES[name]}",
                    field=name,
                )
            if length is None:
                length = array.shape[0]
            elif array.shape[0] != length:
                raise ContractError(
                    "unequal_lengths",
                    "all columns must have the same length",
                    field=name,
                )

    def __len__(self) -> int:
        return self.entry_ts.shape[0]

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Trades):
            return NotImplemented
        return self.overflow == other.overflow and all(
            np.array_equal(getattr(self, name), getattr(other, name)) for name in FIELDS
        )

    def record(self, index: int) -> Trade:
        stop = int(self.stop_price[index])
        target = int(self.target_price[index])
        return Trade(
            entry_ts=self.entry_ts[index],
            exit_ts=self.exit_ts[index],
            side=int(self.side[index]),
            entry_price=int(self.entry_price[index]),
            exit_price=int(self.exit_price[index]),
            contracts=int(self.contracts[index]),
            exit_reason=ExitReason(int(self.exit_reason[index])),
            gross=float(self.gross[index]),
            costs=float(self.costs[index]),
            net=float(self.net[index]),
            ambiguous=bool(self.ambiguous[index]),
            group_id=int(self.group_id[index]),
            mae=int(self.mae[index]),
            mfe=int(self.mfe[index]),
            stop_price=None if stop == 0 else stop,
            target_price=None if target == 0 else target,
        )
