import numpy as np
import pytest

from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy
from trading_core.engine.rules import Rules
from trading_core.engine.run import Signals
from trading_core.instruments.model import Instrument


@pytest.fixture
def SIMPLE():
    return Instrument(
        source_folder="SIMPLE_N",
        source_symbol="SIMPLE$N",
        price_scale=1,
        tick_size=1,
        point_value=2.0,
        currency="BRL",
        timezone="UTC",
        clock_offset_minutes=0,
        brokerage=1.0,
        fees=0.5,
        slippage_ticks=1,
        holdout_months=6,
    )


@pytest.fixture
def CENTS():
    return Instrument(
        source_folder="ALPHA_P",
        source_symbol="ALPHA$P",
        price_scale=100,
        tick_size=0.25,
        point_value=5.0,
        currency="USD",
        timezone="UTC",
        clock_offset_minutes=360,
        brokerage=0.5,
        fees=0.25,
        slippage_ticks=1,
        holdout_months=6,
    )


@pytest.fixture
def bars_at():
    def build(minutes, ohlc, day="2026-03-02"):
        matrix = np.array(ohlc, dtype=np.int64)
        stamps = np.datetime64(day, "us") + np.array(minutes, dtype="timedelta64[m]")
        return {
            "ts": stamps,
            "open": matrix[:, 0].copy(),
            "high": matrix[:, 1].copy(),
            "low": matrix[:, 2].copy(),
            "close": matrix[:, 3].copy(),
            "volume": np.ones(len(minutes), dtype=np.int64),
        }

    return build


@pytest.fixture
def bars_span():
    def build(rows):
        matrix = np.array([row[1:] for row in rows], dtype=np.int64)
        stamps = np.array([row[0] for row in rows], dtype="datetime64[us]")
        return {
            "ts": stamps,
            "open": matrix[:, 0].copy(),
            "high": matrix[:, 1].copy(),
            "low": matrix[:, 2].copy(),
            "close": matrix[:, 3].copy(),
            "volume": np.ones(len(rows), dtype=np.int64),
        }

    return build


@pytest.fixture
def empty_bars():
    def build():
        return {
            "ts": np.array([], dtype="datetime64[us]"),
            "open": np.array([], dtype=np.int64),
            "high": np.array([], dtype=np.int64),
            "low": np.array([], dtype=np.int64),
            "close": np.array([], dtype=np.int64),
            "volume": np.array([], dtype=np.int64),
        }

    return build


@pytest.fixture
def make_signals():
    def build(count, entry_long=(), entry_short=(), exit_long=None, exit_short=None):
        def flags(indices):
            out = np.zeros(count, dtype=np.bool_)
            for index in indices:
                out[index] = True
            return out

        return Signals(
            entry_long=flags(entry_long),
            entry_short=flags(entry_short),
            exit_long=None if exit_long is None else flags(exit_long),
            exit_short=None if exit_short is None else flags(exit_short),
        )

    return build


@pytest.fixture
def make_rules():
    def build(**overrides):
        values = {
            "direction": "both",
            "weekdays": (1, 2, 3, 4, 5),
            "entry_start": 540,
            "entry_end": 1020,
            "forced_close": 1050,
            "contracts": 1,
            "exit_mode": "opposite_signal",
            "slippage_ticks": 1,
            "capacity": 100,
        }
        values.update(overrides)
        return Rules(**values)

    return build


@pytest.fixture
def stamp():
    def build(day, minute):
        return np.datetime64(day, "us") + np.timedelta64(minute, "m")

    return build


@pytest.fixture
def param():
    def build(name, kind_type, low, high, default):
        return ParamSpec(
            name=name,
            label=name.title(),
            kind="signal",
            type=kind_type,
            min=low,
            max=high,
            default=default,
            step=1 if kind_type == "int" else 0.5,
            step_mode="fixed",
        )

    return build


@pytest.fixture
def make_strategy():
    def build(signal, *, params=(), warmup=None, own_exit=False):
        return Strategy(
            name="sample_signal",
            label="Sinal de amostra",
            params=params,
            warmup=(lambda values: 0) if warmup is None else warmup,
            signal=signal,
            own_exit=own_exit,
        )

    return build
