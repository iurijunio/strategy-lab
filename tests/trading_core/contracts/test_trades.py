from dataclasses import FrozenInstanceError

import numpy as np
import pytest

from trading_core.contracts.errors import ContractError
from trading_core.contracts.trades import (
    DTYPES,
    FIELDS,
    SCHEMA_VERSION,
    ExitReason,
    Trade,
    Trades,
)

BASE = {
    "entry_ts": ["2026-01-05T09:00:00", "2026-01-05T09:10:00", "2026-01-05T09:20:00"],
    "exit_ts": ["2026-01-05T09:05:00", "2026-01-05T09:15:00", "2026-01-05T09:25:00"],
    "side": [1, -1, 1],
    "entry_price": [1000, 2000, 1500],
    "exit_price": [1010, 1990, 1510],
    "contracts": [2, 1, 3],
    "exit_reason": [
        int(ExitReason.TARGET),
        int(ExitReason.STOP),
        int(ExitReason.SIGNAL),
    ],
    "gross": [20.0, -10.0, 10.0],
    "costs": [1.5, 1.0, 0.5],
    "net": [18.5, -11.0, 9.5],
    "ambiguous": [False, False, False],
    "group_id": [7, 8, 9],
    "mae": [-4, -12, -3],
    "mfe": [12, 2, 8],
    "stop_price": [995, 2010, 0],
    "target_price": [1010, 0, 0],
}


def arrays(**overrides):
    data = {**BASE, **overrides}
    return {name: np.array(data[name], dtype=DTYPES[name]) for name in FIELDS}


def make_trades(**overrides):
    columns = arrays(**overrides)
    return Trades(**columns)


def expect_trades_error(reason, field, **overrides):
    with pytest.raises(ContractError) as exc:
        make_trades(**overrides)
    error = exc.value
    assert error.reason == reason
    assert error.field == field
    assert error.strategy is None
    return error


def test_format_metadata():
    assert SCHEMA_VERSION == 1
    assert FIELDS == (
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
    assert DTYPES == {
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


def test_exit_reason_enum():
    assert [member.name for member in ExitReason] == [
        "STOP",
        "TARGET",
        "SIGNAL",
        "CLOSE_TIME",
        "LIMIT",
        "PROTECTION",
    ]
    assert [int(member) for member in ExitReason] == [0, 1, 2, 3, 4, 5]


def test_container_length_frozen_equality_and_schema():
    trades = make_trades()
    same = make_trades()
    assert len(trades) == 3
    assert trades.schema_version == 1
    assert trades.overflow is False
    assert trades == same
    assert trades != object()
    assert trades != make_trades(exit_price=[1011, 1990, 1510])
    assert trades != Trades(**arrays(), overflow=True)
    with pytest.raises(FrozenInstanceError):
        trades.overflow = True


def test_overflow_mark_accepted():
    trades = make_trades()
    overflowed = Trades(**arrays(), overflow=True)
    assert trades.overflow is False
    assert overflowed.overflow is True


def test_empty_container_accepted():
    empty = {name: np.array([], dtype=DTYPES[name]) for name in FIELDS}
    trades = Trades(**empty)
    assert len(trades) == 0
    assert trades.overflow is False


def test_record_view_prices_and_absent_levels():
    trades = make_trades()
    first = trades.record(0)
    second = trades.record(1)
    third = trades.record(2)
    assert isinstance(first, Trade)
    assert first.entry_ts == np.datetime64("2026-01-05T09:00:00", "us")
    assert first.exit_ts == np.datetime64("2026-01-05T09:05:00", "us")
    assert first.side == 1
    assert type(first.side) is int
    assert first.entry_price == 1000
    assert first.exit_price == 1010
    assert first.contracts == 2
    assert first.exit_reason is ExitReason.TARGET
    assert first.gross == 20.0
    assert first.costs == 1.5
    assert first.net == 18.5
    assert first.ambiguous is False
    assert first.group_id == 7
    assert first.mae == -4
    assert first.mfe == 12
    assert first.stop_price == 995
    assert first.target_price == 1010
    assert second.exit_reason is ExitReason.STOP
    assert second.stop_price == 2010
    assert second.target_price is None
    assert third.exit_reason is ExitReason.SIGNAL
    assert third.stop_price is None
    assert third.target_price is None


def test_unequal_lengths_rejected():
    expect_trades_error(
        "unequal_lengths",
        "exit_ts",
        exit_ts=BASE["exit_ts"][:2],
    )


@pytest.mark.parametrize(
    "field,bad_dtype",
    [
        ("entry_ts", "datetime64[ns]"),
        ("exit_ts", "int64"),
        ("side", "int64"),
        ("entry_price", "int32"),
        ("exit_price", "float64"),
        ("contracts", "int32"),
        ("exit_reason", "int64"),
        ("gross", "float32"),
        ("costs", "int64"),
        ("net", "float32"),
        ("ambiguous", "int8"),
        ("group_id", "int32"),
        ("mae", "float64"),
        ("mfe", "int32"),
        ("stop_price", "float64"),
        ("target_price", "int32"),
    ],
)
def test_wrong_dtype_rejected(field, bad_dtype):
    columns = arrays()
    columns[field] = columns[field].astype(bad_dtype)
    with pytest.raises(ContractError) as exc:
        Trades(**columns)
    error = exc.value
    assert error.reason == "wrong_dtype"
    assert error.field == field


def test_non_array_rejected():
    columns = arrays()
    columns["side"] = list(BASE["side"])
    with pytest.raises(ContractError) as exc:
        Trades(**columns)
    assert exc.value.reason == "not_array"
    assert exc.value.field == "side"


def test_two_dimensional_column_rejected():
    columns = arrays()
    columns["ambiguous"] = columns["ambiguous"].reshape(1, 3)
    with pytest.raises(ContractError) as exc:
        Trades(**columns)
    assert exc.value.reason == "not_1d"
    assert exc.value.field == "ambiguous"


@pytest.mark.parametrize("overflow", [1, 0, "yes", None])
def test_non_bool_overflow_rejected(overflow):
    with pytest.raises(ContractError) as exc:
        Trades(**arrays(), overflow=overflow)
    error = exc.value
    assert error.reason == "invalid_overflow"
    assert error.field == "overflow"
