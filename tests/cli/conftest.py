import hashlib
import json
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import pytest

from strategy_lab.cli.main import main


@pytest.fixture(autouse=True)
def isolated_duckdb_temp(monkeypatch, tmp_path):
    from strategy_lab.platform import temp_cleanup

    root = tmp_path / "system-temp"
    root.mkdir()
    monkeypatch.setenv("TEMP", str(root))
    monkeypatch.setenv("TMP", str(root))
    monkeypatch.setenv("TMPDIR", str(root))
    monkeypatch.setattr(temp_cleanup, "system_temp_dir", lambda: root)


FACTORY = {
    "max_parallel_jobs": 1,
    "max_memory_mb": 1024,
    "data_path": "data",
    "cores": 1,
    "signal_cache_mb": 128,
}
AUTO = {
    "cores_fraction": "2/3",
    "memory_fraction": "1/4",
    "min_cores": 1,
    "min_memory_mb": 1024,
}
DEVICE = dict(FACTORY)
IMPORT = {"source_path": "data/source"}
SHEET = {
    "source_folder": "ALPHA_P",
    "source_symbol": "ALPHA$P",
    "price_scale": 100,
    "tick_size": 0.25,
    "point_value": 2.5,
    "currency": "USD",
    "timezone": "UTC",
    "clock_offset_minutes": -180,
    "brokerage": 0.1,
    "fees": 0.05,
    "slippage_ticks": 1,
    "holdout_months": 6,
}
BETA_SHEET = {**SHEET, "source_folder": "BETA_P", "source_symbol": "BETA$P"}
DEFINITIONS = (
    "symbol VARCHAR, ts TIMESTAMP, open BIGINT, high BIGINT, low BIGINT, "
    "close BIGINT, volume BIGINT"
)


class CandlesEnv:
    beta_sheet = BETA_SHEET

    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path

    @staticmethod
    def write_json(path: Path, value: Any) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def make_project(self, name: str = "project") -> Path:
        root = self.tmp_path / name
        defaults = root / "configs" / "defaults"
        self.write_json(defaults / "device.json", DEVICE)
        self.write_json(defaults / "import.json", IMPORT)
        self.write_json(defaults / "instruments" / "alpha.json", SHEET)
        return root

    def add_sheet(self, root: Path, instrument: str, sheet: dict[str, Any]) -> Path:
        path = root / "configs" / "defaults" / "instruments" / f"{instrument}.json"
        return self.write_json(path, sheet)

    @staticmethod
    def row(ts: datetime, symbol: str = "ALPHA$P", volume: int = 1) -> tuple:
        return (symbol, ts, 10000, 10025, 9975, 10000, volume)

    def write_source(
        self,
        root: Path,
        folder: str,
        year: int,
        rows: list[tuple],
    ) -> None:
        path = root / "data" / "source" / folder / f"year={year}" / "data.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            connection = duckdb.connect(":memory:", config={"temp_directory": temp})
            try:
                connection.execute(f"CREATE TABLE data ({DEFINITIONS})")
                with connection.appender("data") as appender:
                    for row in rows:
                        appender.append_row(*row)
                connection.sql("SELECT * FROM data").write_parquet(
                    str(path), compression="zstd"
                )
            finally:
                connection.close()

    @staticmethod
    def hash_tree(path: Path) -> dict[str, str]:
        if not path.exists():
            return {}
        return {
            item.relative_to(path).as_posix(): hashlib.sha256(
                item.read_bytes()
            ).hexdigest()
            for item in sorted(path.rglob("*"))
            if item.is_file()
        }

    @staticmethod
    def ok(run, argv: list[str], root: Path) -> dict[str, Any]:
        code, out, err = run(argv, root)
        assert (code, err) == (0, "")
        return json.loads(out)

    @staticmethod
    def fail(
        run,
        argv: list[str],
        root: Path,
        expected: str,
    ) -> dict[str, Any]:
        code, out, err = run(argv, root)
        assert code == 1 and out == ""
        payload = json.loads(err)
        assert payload["code"] == expected
        assert payload["message"] and payload["hint"]
        return payload

    def write_two_months(self, root: Path) -> None:
        self.write_source(
            root,
            "ALPHA_P",
            2024,
            [
                self.row(datetime(2024, 1, 10, 9, 0), volume=1),
                self.row(datetime(2024, 1, 10, 9, 1), volume=2),
                self.row(datetime(2024, 2, 15, 10, 10), volume=3),
            ],
        )

    def import_two_months(self, run, root: Path) -> dict[str, Any]:
        self.write_two_months(root)
        return self.ok(run, ["candles", "import", "alpha"], root)

    @staticmethod
    def delete_answer(name: str, candles: int, months: int) -> dict[str, Any]:
        return {
            "instrument": name,
            "deleted_candles": candles,
            "deleted_months": months,
        }

    @staticmethod
    def list_item(
        name: str,
        count: int = 0,
        first: str | None = None,
        last: str | None = None,
        months: int | None = None,
        cut: str | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        return {
            "instrument": name,
            "count": count,
            "first_candle": first,
            "last_candle": last,
            "holdout_months": months,
            "cut": cut,
            "error": error,
        }


@pytest.fixture
def env(tmp_path: Path) -> CandlesEnv:
    return CandlesEnv(tmp_path)


def _snapshot(path: Path) -> dict[str, bytes]:
    return {
        item.relative_to(path).as_posix(): item.read_bytes()
        for item in sorted(path.rglob("*"))
        if item.is_file()
    }


def _write_factory(root: Path, content: Any) -> Path:
    path = root / "configs" / "defaults" / "device.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(json.dumps(content), encoding="utf-8")
    return path


def _write_user(root: Path, content: bytes | str) -> Path:
    path = root / "configs" / "device.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    _write_factory(root, FACTORY)
    auto = root / "configs" / "defaults" / "device_auto.json"
    auto.write_text(json.dumps(AUTO), encoding="utf-8")
    defaults = root / "configs" / "defaults"
    before = _snapshot(defaults)
    yield root
    assert _snapshot(defaults) == before


@pytest.fixture
def run(capsys):
    def invoke(argv, root=None):
        code = main(argv, root)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return invoke


@pytest.fixture
def write_user():
    return _write_user


@pytest.fixture
def write_factory():
    return _write_factory


@pytest.fixture
def defaults_snapshot(project):
    def snapshot_now():
        return _snapshot(project / "configs" / "defaults")

    return snapshot_now
