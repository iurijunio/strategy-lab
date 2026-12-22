import numpy as np
import pytest

from trading_core.contracts.trades import DTYPES, FIELDS, ExitReason, Trades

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


class Sample:
    base = BASE

    def columns(self):
        return {name: list(BASE[name]) for name in FIELDS}

    def to_trades(self, cols, overflow=False):
        arrays = {name: np.array(cols[name], dtype=DTYPES[name]) for name in FIELDS}
        return Trades(**arrays, overflow=overflow)

    def make(self):
        return self.to_trades(self.columns())

    def change(self, field, index, value, overflow=False):
        cols = self.columns()
        cols[field][index] = value
        return self.to_trades(cols, overflow=overflow)

    def changes(self, *items, overflow=False):
        cols = self.columns()
        for field, index, value in items:
            cols[field][index] = value
        return self.to_trades(cols, overflow=overflow)

    def take(self, count, offset=0):
        return self.to_trades(
            {
                name: values[offset : offset + count]
                for name, values in self.columns().items()
            }
        )

    def pick(self, *indices):
        cols = self.columns()
        return self.to_trades(
            {
                name: [values[index] for index in indices]
                for name, values in cols.items()
            }
        )

    def swap(self, first, second):
        cols = self.columns()
        for name in FIELDS:
            cols[name][first], cols[name][second] = (
                cols[name][second],
                cols[name][first],
            )
        return self.to_trades(cols)

    def fields(self, result):
        return [difference.field for difference in result.differences]


@pytest.fixture
def sample():
    return Sample()
