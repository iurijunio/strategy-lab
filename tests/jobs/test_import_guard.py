import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from job_support import instrument_model, make_project
from source_support import write_source

from strategy_lab.errors import SlabError
from strategy_lab.jobs.prepare import import_guard
from strategy_lab.storage.candles.catalog import list_entries
from strategy_lab.storage.candles.maintenance import delete_candles
from trading_core.instruments.model import Instrument

SHEET = {
    "source_folder": "ALPHA_P",
    "source_symbol": "ALPHA$P",
    "price_scale": 100,
    "tick_size": 0.25,
    "point_value": 2.5,
    "currency": "USD",
    "timezone": "America/Sao_Paulo",
    "clock_offset_minutes": 0,
    "brokerage": 0.1,
    "fees": 0.05,
    "slippage_ticks": 1,
    "holdout_months": 6,
}


def make_root(tmp_path):
    root = tmp_path / "project"
    path = root / "configs" / "defaults" / "import.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"source_path": "source"}), encoding="utf-8")
    data_path = root / "data"
    data_path.mkdir()
    return root, data_path


def make_instrument():
    return Instrument(**SHEET)


def test_successful_import_writes_day_marker_even_without_changes(
    tmp_path, monkeypatch
):
    root, data_path = make_root(tmp_path)
    calls = []

    def fake_import(path, source, name, instrument, **kwargs):
        calls.append((path, source, name, instrument))
        return type("Result", (), {"added": 0, "corrected": 0, "months_written": ()})()

    monkeypatch.setattr(import_guard, "import_candles", fake_import)
    monkeypatch.setattr(import_guard, "list_entries", lambda path, name: [object()])
    now = datetime(2026, 1, 2, 1, 0, tzinfo=timezone.utc)
    first = import_guard.import_if_due(
        data_path, root, "alpha", make_instrument(), now=now
    )
    assert first is None
    assert len(calls) == 1
    marker = import_guard.marker_path(data_path, "alpha")
    assert marker.is_file()
    assert marker.read_text(encoding="utf-8").strip() == "2026-01-01"
    assert not list(marker.parent.glob("*.tmp"))
    second = import_guard.import_if_due(
        data_path, root, "alpha", make_instrument(), now=now
    )
    assert second is None
    assert len(calls) == 1
    later = datetime(2026, 1, 3, 12, 0, tzinfo=timezone.utc)
    import_guard.import_if_due(data_path, root, "alpha", make_instrument(), now=later)
    assert len(calls) == 2


def test_failed_import_with_stored_candles_returns_warning(tmp_path, monkeypatch):
    root, data_path = make_root(tmp_path)
    calls = []

    def failing(*args, **kwargs):
        calls.append(args)
        raise SlabError("source_not_found", "missing source", "fix source")

    monkeypatch.setattr(import_guard, "import_candles", failing)
    monkeypatch.setattr(import_guard, "list_entries", lambda path, name: [object()])
    warning = import_guard.import_if_due(
        data_path,
        root,
        "alpha",
        make_instrument(),
        now=datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc),
    )
    assert warning is not None
    assert (warning.code, warning.message) == ("source_not_found", "missing source")
    assert not import_guard.marker_path(data_path, "alpha").exists()
    assert calls


def test_failed_import_without_stored_candles_fails(tmp_path, monkeypatch):
    root, data_path = make_root(tmp_path)

    def failing(*args, **kwargs):
        raise SlabError("source_not_found", "missing source", "fix source")

    monkeypatch.setattr(import_guard, "import_candles", failing)
    monkeypatch.setattr(import_guard, "list_entries", lambda path, name: [])
    with pytest.raises(SlabError) as info:
        import_guard.import_if_due(
            data_path,
            root,
            "alpha",
            make_instrument(),
            now=datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc),
        )
    assert info.value.code == "source_not_found"
    assert not import_guard.marker_path(data_path, "alpha").exists()


def test_matching_marker_does_not_hide_deleted_candles(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    write_source(project.root)
    now = datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc)
    instrument = instrument_model(project.sheet)
    assert (
        import_guard.import_if_due(
            project.data_path, project.root, "alpha", instrument, now=now
        )
        is None
    )
    assert import_guard.read_import_day(project.data_path, "alpha") == "2026-01-02"
    assert list_entries(project.data_path, "alpha")
    delete_candles(project.data_path, "alpha")
    assert list_entries(project.data_path, "alpha") == []
    assert (
        import_guard.import_if_due(
            project.data_path, project.root, "alpha", instrument, now=now
        )
        is None
    )
    assert list_entries(project.data_path, "alpha")


def test_marker_path_and_day_use_instrument_timezone(tmp_path):
    root, data_path = make_root(tmp_path)
    moment = datetime(2026, 1, 2, 1, 0, tzinfo=timezone.utc)
    assert import_guard.local_import_day(make_instrument(), moment) == date(2026, 1, 1)
    assert import_guard.marker_path(data_path, "alpha") == (
        data_path / "import_days" / "alpha.txt"
    )
    import_guard.write_import_day(data_path, "alpha", date(2026, 2, 3))
    assert import_guard.read_import_day(data_path, "alpha") == "2026-02-03"
    assert import_guard.read_import_day(data_path, "missing") is None


@pytest.mark.parametrize("code", ["memory_limit", "worker_interrupted"])
def test_wait_checkpoint_failures_are_not_import_warnings(tmp_path, monkeypatch, code):
    root, data_path = make_root(tmp_path)

    def failing(*args, **kwargs):
        raise SlabError(code, "stopped during wait", "try again")

    monkeypatch.setattr(import_guard, "import_candles", failing)
    monkeypatch.setattr(import_guard, "list_entries", lambda path, name: [object()])
    with pytest.raises(SlabError) as info:
        import_guard.import_if_due(
            data_path,
            root,
            "alpha",
            make_instrument(),
            now=datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc),
        )
    assert info.value.code == code
