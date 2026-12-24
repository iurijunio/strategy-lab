from copy import deepcopy

import pytest
from job_support import (
    INSTRUMENT,
    SHEET,
    STRATEGY,
    STRATEGY_NAME,
    make_project,
    write_json,
)
from source_support import write_source

from results_support import TWO_ROUNDS, run_small_search

from job_support import result_folder
from strategy_lab.jobs.manage.results import export_search_results, search_results
from strategy_lab.jobs.manage.start import start_search
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.queue.tasks import get_task


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def new_strategy():
    strategy = deepcopy(STRATEGY)
    strategy["exit_modes"] = TWO_ROUNDS["exit_modes"]
    strategy["instruments"][INSTRUMENT]["channel_period"]["default"] = {
        "from": 3,
        "to": 3,
        "step": 1,
        "test_zero": False,
    }
    return strategy


def new_sheet():
    sheet = deepcopy(SHEET)
    sheet["stop_points"] = {"default": {"from": 300, "to": 400, "step": 100}}
    return sheet


def test_lost_database_old_task_folder_never_feeds_new_results(tmp_path):
    old_project = make_project(
        tmp_path, name="shared", strategy={"exit_modes": TWO_ROUNDS["exit_modes"]}
    )
    old_task = run_small_search(old_project)
    assert old_task.id == 1
    old_configuration = get_task(old_project.data_path, old_task.id).configuration
    assert old_configuration is not None
    old_results = search_results(old_project.root, old_task.id, page_size=1000)
    assert old_results["lines"]
    old_folder = old_project.data_path / result_folder(old_project, old_task.id)
    old_files = sorted(
        path.relative_to(old_folder).as_posix()
        for path in old_folder.rglob("*.parquet")
    )
    assert len(old_files) == 4
    old_bytes = {name: (old_folder / name).read_bytes() for name in old_files}

    for name in ("slab.db", "slab.db-wal", "slab.db-shm"):
        path = old_project.data_path / name
        if path.exists():
            path.unlink()

    strategy = new_strategy()
    sheet = new_sheet()
    write_json(
        old_project.root / "configs/defaults/strategies/channel_breakout.json",
        strategy,
    )
    write_json(
        old_project.root / "configs/defaults/instruments/alpha.json",
        sheet,
    )
    write_source(old_project.root)
    started = start_search(old_project.root, STRATEGY_NAME, INSTRUMENT)
    assert started["id"] == 1
    answer = run_worker(old_project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    new_configuration = get_task(old_project.data_path, 1).configuration
    assert new_configuration != old_configuration
    new_results = search_results(old_project.root, 1, page_size=1000)
    assert new_results["lines"]
    assert new_results["lines"] != old_results["lines"]
    assert (
        sorted(
            path.relative_to(old_folder).as_posix()
            for path in old_folder.rglob("*.parquet")
        )
        == old_files
    )
    assert any(
        (old_folder / name).read_bytes() != old_bytes[name] for name in old_files
    )

    clean_project = make_project(
        tmp_path,
        name="clean",
        strategy=new_strategy(),
        sheet=new_sheet(),
    )
    clean_task = run_small_search(clean_project)
    clean_results = search_results(clean_project.root, clean_task.id, page_size=1000)
    assert new_results == clean_results
    new_export = tmp_path / "new.csv"
    clean_export = tmp_path / "clean.csv"
    export_search_results(old_project.root, 1, new_export)
    export_search_results(clean_project.root, clean_task.id, clean_export)
    assert new_export.read_bytes() == clean_export.read_bytes()
