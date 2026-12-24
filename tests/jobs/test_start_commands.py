import json

import pytest
from job_support import INSTRUMENT, STRATEGY_NAME, make_project, write_json

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.start import start_search
from strategy_lab.storage.queue.tasks import list_tasks


def test_start_checks_config_before_storing_anything(tmp_path):
    missing = make_project(tmp_path, candles=False, marker=False, name="missing")
    (missing.root / "configs/defaults/instruments/alpha.json").unlink()
    with pytest.raises(SlabError) as info:
        start_search(missing.root, STRATEGY_NAME, INSTRUMENT)
    assert info.value.code == "instrument_not_found"
    assert not (missing.data_path / "slab.db").exists()
    bad = make_project(tmp_path, candles=False, marker=False, name="badstrategy")
    with pytest.raises(SlabError) as info:
        start_search(bad.root, "missing_strategy", INSTRUMENT)
    assert info.value.code == "strategy_not_found"
    assert not (bad.data_path / "slab.db").exists()
    invalid = make_project(tmp_path, candles=False, marker=False, name="invalid")
    sheet_path = invalid.root / "configs/defaults/instruments/alpha.json"
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    sheet["trading_days"] = []
    write_json(sheet_path, sheet)
    with pytest.raises(SlabError) as info:
        start_search(invalid.root, STRATEGY_NAME, INSTRUMENT)
    assert info.value.code == "config_invalid_value"
    assert info.value.file == "configs/defaults/instruments/alpha.json"
    assert not (invalid.data_path / "slab.db").exists()


def test_start_queues_new_task_from_zero(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    first = start_search(project.root, STRATEGY_NAME, INSTRUMENT)
    second = start_search(project.root, STRATEGY_NAME, INSTRUMENT)
    assert first["id"] != second["id"]
    assert first["state"] == second["state"] == "queued"
    assert "slab worker" in json.dumps(first)
    tasks = list_tasks(project.data_path)
    assert [item.id for item in tasks] == [first["id"], second["id"]]
    assert [item.state for item in tasks] == ["queued", "queued"]
