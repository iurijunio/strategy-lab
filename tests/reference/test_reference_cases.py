import importlib.util
import json
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest

from trading_core.candles.signature import signature
from trading_core.candles.source import read_source
from trading_core.conformance.compare import compare_trades
from trading_core.contracts.trades import DTYPES, FIELDS, ExitReason, Trades
from trading_core.engine.function_check import check_signal
from trading_core.engine.rules import Rules
from trading_core.engine.run import run_strategy
from trading_core.instruments.model import Instrument
from trading_core.strategies.channel_breakout import strategy


def _load(name):
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"reference_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checks = _load("checks")
ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data" / "source" / "WIN_N"
WIN_SHEET = ROOT / "configs" / "defaults" / "instruments" / "win.json"
REASONS = {reason.name.lower(): int(reason) for reason in ExitReason}
TOLERANCE = 0.000001
CASES = json.loads(checks.INDEX_PATH.read_text(encoding="utf-8"))["cases"]


@lru_cache(maxsize=1)
def _reference():
    return checks.load_reference()


@pytest.fixture(scope="session", autouse=True)
def checked_strategy():
    check_signal(strategy)
    return strategy


@pytest.fixture(scope="session")
def reference():
    return _reference()


@pytest.fixture(scope="session")
def index(reference):
    return reference[0]


@pytest.fixture(scope="session")
def instrument(index):
    return Instrument(**index["instrument"])


@pytest.fixture(scope="session")
def candles(index, instrument):
    paths = sorted(
        path
        for path in SOURCE.glob("year=*/*.parquet")
        if 2021 <= int(path.parent.name.split("=")[1]) <= 2025
    )
    loaded = read_source(
        paths, instrument, start=date(2021, 3, 16), end=date(2026, 1, 1)
    )
    assert len(loaded) == 660813
    errors = checks.check_signature(
        index,
        signature(loaded),
        len(loaded),
        str(loaded.ts[0]),
        str(loaded.ts[-1]),
    )
    assert errors == [], errors
    return loaded


@pytest.fixture(scope="session")
def bars(candles):
    return {
        "ts": candles.ts,
        "open": candles.open,
        "high": candles.high,
        "low": candles.low,
        "close": candles.close,
        "volume": candles.volume,
    }


def _to_trades(rows):
    ordered = sorted(rows, key=lambda row: row["group_id"])
    columns = {
        "entry_ts": [row["entry_ts"] for row in ordered],
        "exit_ts": [row["exit_ts"] for row in ordered],
        "side": [row["side"] for row in ordered],
        "entry_price": [row["entry_price"] for row in ordered],
        "exit_price": [row["exit_price"] for row in ordered],
        "contracts": [row["contracts"] for row in ordered],
        "exit_reason": [REASONS[row["exit_reason"]] for row in ordered],
        "gross": [row["gross"] for row in ordered],
        "costs": [row["costs"] for row in ordered],
        "net": [row["net"] for row in ordered],
        "ambiguous": [False] * len(ordered),
        "group_id": [row["group_id"] for row in ordered],
        "mae": [row["mae"] for row in ordered],
        "mfe": [row["mfe"] for row in ordered],
        "stop_price": [
            0 if row["stop_price"] is None else row["stop_price"] for row in ordered
        ],
        "target_price": [
            0 if row["target_price"] is None else row["target_price"] for row in ordered
        ],
    }
    arrays = {name: np.array(columns[name], dtype=DTYPES[name]) for name in FIELDS}
    return Trades(**arrays)


@pytest.fixture(scope="session")
def expected_by_case(reference):
    index, rows = reference
    grouped = {}
    for row in rows:
        grouped.setdefault(row["case_id"], []).append(row)
    return {
        case["case_id"]: _to_trades(grouped.get(case["case_id"], []))
        for case in index["cases"]
    }


def _rules(case, *, slippage_ticks=None):
    return Rules(
        direction=case["direction"],
        weekdays=tuple(case["weekdays"]),
        entry_start=case["entry_start"],
        entry_end=case["entry_end"],
        forced_close=case["close_time"],
        contracts=case["contracts"],
        exit_mode=case["exit_mode"],
        slippage_ticks=(
            case["slippage_ticks"] if slippage_ticks is None else slippage_ticks
        ),
        capacity=case["trade_count"] + 1,
        stop_points=case["stop_points"],
        stop_percent=case["stop_percent"],
        target_multiple=case["target_multiple"],
    )


def _values(case):
    return {
        "channel_period": case["channel_period"],
        "offset_ticks": case["offset_ticks"],
        "min_width_points": case["min_width_points"],
    }


def _run(case, bars, instrument, *, rules=None):
    rules = _rules(case) if rules is None else rules
    return run_strategy(
        strategy,
        _values(case),
        bars,
        int(case["timeframe"][1:]),
        rules,
        instrument,
    )


@pytest.fixture(scope="session")
def run_case(bars, instrument):
    cache = {}

    def run(case):
        case_id = case["case_id"]
        if case_id not in cache:
            cache[case_id] = _run(case, bars, instrument)
        return cache[case_id]

    return run


def _compare(case, expected, actual):
    return compare_trades(
        expected, actual, expected_ambiguous_total=case["ambiguous_total"]
    )


def _message(case, detail):
    return f"{case['case_id']} settings={json.dumps(case, sort_keys=True)}\n{detail}"


def _replace(trades, **changes):
    columns = {name: getattr(trades, name) for name in FIELDS}
    columns.update(changes)
    return Trades(**columns, overflow=trades.overflow)


def _drop_last(trades):
    columns = {name: getattr(trades, name)[:-1].copy() for name in FIELDS}
    return Trades(**columns, overflow=trades.overflow)


@pytest.fixture(scope="session")
def proof_case(index):
    return min(index["cases"], key=lambda case: case["trade_count"])


def test_reference_instrument_matches_default_sheet(index, instrument):
    sheet = json.loads(WIN_SHEET.read_text(encoding="utf-8"))
    sheet = {key: sheet[key] for key in Instrument.model_fields}
    assert index["instrument"] == sheet
    assert Instrument(**sheet) == instrument


@pytest.mark.parametrize("case", CASES, ids=[case["case_id"] for case in CASES])
def test_reference_case_matches(case, expected_by_case, run_case):
    expected = expected_by_case[case["case_id"]]
    actual = run_case(case)
    comparison = _compare(case, expected, actual)
    assert comparison.equal, _message(case, comparison.render())
    assert actual.overflow is False, _message(case, "overflow is true")
    assert len(actual) == case["trade_count"], _message(
        case, f"trade_count expected {case['trade_count']} actual {len(actual)}"
    )
    for name in ("gross", "costs", "net"):
        total = float(np.sum(getattr(actual, name), dtype=np.float64))
        expected_sum = case[f"{name}_sum"]
        assert abs(total - expected_sum) <= TOLERANCE, _message(
            case, f"{name}_sum expected {expected_sum} actual {total}"
        )


def test_comparison_catches_altered_trades(
    proof_case, expected_by_case, run_case, bars, instrument
):
    case = proof_case
    expected = expected_by_case[case["case_id"]]
    actual = run_case(case)
    baseline = _compare(case, expected, actual)
    assert baseline.equal, baseline.render()

    shifted_price = actual.exit_price.copy()
    shifted_price[0] += instrument.tick_in_stored_units
    shifted = _compare(case, expected, _replace(actual, exit_price=shifted_price))
    assert not shifted.equal
    assert any(item.field == "exit_price" for item in shifted.differences)

    dropped = _compare(case, expected, _drop_last(actual))
    assert not dropped.equal
    assert dropped.kind == "missing"

    wrong_rules = _rules(case, slippage_ticks=case["slippage_ticks"] + 1)
    wrong = _run(case, bars, instrument, rules=wrong_rules)
    mispriced = _compare(case, expected, wrong)
    assert not mispriced.equal
    assert any(
        item.field in ("entry_price", "exit_price") for item in mispriced.differences
    )
