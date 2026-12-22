import copy
import importlib.util
import json
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from trading_core.candles.signature import signature
from trading_core.candles.source import read_source
from trading_core.instruments.model import Instrument


def _load(name):
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"reference_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checks = _load("checks")
trade_rules = _load("trade_rules")
ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data" / "source" / "WIN_N"
WIN_SHEET = ROOT / "configs" / "defaults" / "instruments" / "win.json"


@lru_cache(maxsize=1)
def source_candles():
    sheet = json.loads(WIN_SHEET.read_text(encoding="utf-8"))
    sheet = {key: sheet[key] for key in Instrument.model_fields}
    paths = sorted(
        path
        for path in SOURCE.glob("year=*/data_0.parquet")
        if 2021 <= int(path.parent.name.split("=")[1]) <= 2025
    )
    return read_source(
        paths, Instrument(**sheet), start=date(2021, 3, 16), end=date(2026, 1, 1)
    )


def test_reference_files_are_consistent():
    index, trades = checks.load_reference()
    errors = []
    errors += checks.check_cases(index, trades)
    errors += checks.check_period(index, trades)
    errors += checks.check_coverage(index)
    errors += trade_rules.check_trades(index, trades)
    assert errors == []


def test_candle_signature_matches_source():
    index, _ = checks.load_reference()
    candles = source_candles()
    errors = checks.check_signature(
        index, signature(candles), len(candles), str(candles.ts[0]), str(candles.ts[-1])
    )
    assert errors == []


def test_signature_check_catches_altered_sample():
    index, _ = checks.load_reference()
    index = copy.deepcopy(index)
    candles = source_candles()
    index["candles"]["signature"] = "0" * 64
    assert checks.check_signature(
        index, signature(candles), len(candles), str(candles.ts[0]), str(candles.ts[-1])
    )


def test_period_check_catches_altered_sample():
    index, trades = checks.load_reference()
    trades = copy.deepcopy(trades)
    trades[0]["entry_ts"] = datetime(2021, 3, 15, 9, 0)
    assert checks.check_period(index, trades)


def test_cases_check_catches_altered_samples():
    index, trades = checks.load_reference()
    altered = copy.deepcopy(index)
    altered["cases"][0]["trade_count"] += 1
    assert checks.check_cases(altered, trades)
    altered = copy.deepcopy(index)
    altered["cases"][0]["gross_sum"] += 1.0
    assert checks.check_cases(altered, trades)
    altered_trades = copy.deepcopy(trades)
    altered_trades[0]["case_id"] = "missing_case"
    assert checks.check_cases(index, altered_trades)


def test_coverage_check_catches_altered_sample():
    index, _ = checks.load_reference()
    altered = copy.deepcopy(index)
    altered["cases"] = [c for c in altered["cases"] if c["timeframe"] != "M60"]
    assert checks.check_coverage(altered)
    altered = copy.deepcopy(index)
    for case in altered["cases"]:
        if case["exit_mode"] == "reverse":
            case["direction"] = "long"
            break
    assert checks.check_coverage(altered)


def test_trades_check_catches_altered_sample():
    index, trades = checks.load_reference()
    altered = copy.deepcopy(trades)
    altered[0]["side"] = 0
    assert trade_rules.check_trades(index, altered)
    altered = copy.deepcopy(trades)
    altered[0]["exit_reason"] = "bogus"
    assert trade_rules.check_trades(index, altered)
    altered = copy.deepcopy(trades)
    altered[0]["net"] += 1.0
    assert trade_rules.check_trades(index, altered)
