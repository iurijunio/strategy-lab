from dataclasses import replace

from job_support import (
    INSTRUMENT,
    STRATEGY_NAME,
    make_project,
    make_task,
    result_folder,
    tree_hashes,
    write_json,
)

from strategy_lab.jobs.manage.control import resume_job
from strategy_lab.jobs.manage.start import start_search
from strategy_lab.jobs.prepare.setup import prepare_task
from strategy_lab.jobs.prepare.signature import code_signature
from strategy_lab.jobs.state.worker_lock import recover_before_command
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.mining.planning.plan import search_plan
from strategy_lab.storage.candles.catalog import list_entries, replace_months
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import change_state, get_task


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def run_worker_project(project):
    return run_worker(project.root, stream=Quiet(), signature="sig")


def test_resume_after_pause_before_prepare_keeps_click_configuration(tmp_path):
    project = make_project(tmp_path)
    changes = {"search": {"directions": ["short"], "max_tests_per_round": 5}}
    started = start_search(
        project.root, STRATEGY_NAME, INSTRUMENT, changes=changes, run_requested=True
    )
    task = get_task(project.data_path, started["id"])
    assert change_state(project.data_path, task.id, "queued", "running")
    assert change_state(project.data_path, task.id, "running", "paused")
    write_json(
        project.root / "configs" / "search.json",
        {"directions": ["long"], "max_tests_per_round": 50},
    )
    resumed = resume_job(project.root, task.id, run_requested=True)
    assert resumed["state"] == "queued"
    assert get_task(project.data_path, task.id).run_requested is True
    answer = run_worker_project(project)
    assert answer["tasks"][0]["state"] == "done"
    saved = get_task(project.data_path, task.id)
    assert saved.configuration == task.click_configuration
    rounds = list_rounds(project.data_path, task.id)
    assert len(rounds) == 1
    assert ":short:" in rounds[0].round_key


def test_resume_after_crash_keeps_prepared_click_configuration(tmp_path):
    project = make_project(tmp_path)
    changes = {"search": {"directions": ["short"], "max_tests_per_round": 5}}
    started = start_search(
        project.root, STRATEGY_NAME, INSTRUMENT, changes=changes, run_requested=False
    )
    task = get_task(project.data_path, started["id"])
    assert change_state(project.data_path, task.id, "queued", "running")
    signature = code_signature()
    prepared = prepare_task(
        project.root, project.data_path, task.id, signature, checkpoint=lambda: None
    )
    assert prepared.task.configuration == task.click_configuration
    write_json(
        project.root / "configs" / "search.json",
        {"directions": ["long"], "max_tests_per_round": 50},
    )
    recovered, live = recover_before_command(project.data_path)
    assert (recovered, live) == ([task.id], False)
    assert get_task(project.data_path, task.id).failure_code == "worker_crashed"
    resumed = resume_job(project.root, task.id, run_requested=True)
    assert resumed["state"] == "queued"
    answer = run_worker(project.root, stream=Quiet())
    assert answer["tasks"][0]["state"] == "done"
    saved = get_task(project.data_path, task.id)
    assert saved.configuration == task.click_configuration
    assert saved.request == task.request
    rounds = list_rounds(project.data_path, task.id)
    assert len(rounds) == 1
    assert ":short:" in rounds[0].round_key


def test_source_invalid_when_stored_candles_change_between_click_and_start(tmp_path):
    project = make_project(tmp_path)
    changes = {"search": {"directions": ["short"]}}
    started = start_search(
        project.root, STRATEGY_NAME, INSTRUMENT, changes=changes, run_requested=True
    )
    task = get_task(project.data_path, started["id"])
    changed = [
        replace(
            entry,
            price_scale=100,
            timezone="America/Sao_Paulo",
            clock_offset_minutes=60,
        )
        for entry in list_entries(project.data_path, INSTRUMENT)
    ]
    replace_months(project.data_path, INSTRUMENT, changed)
    answer = run_worker_project(project)
    assert answer["tasks"][0]["state"] == "failed"
    saved = get_task(project.data_path, task.id)
    assert saved.failure_code == "source_invalid"
    assert "price_scale" in saved.failure_message
    assert "timezone" in saved.failure_message
    assert "clock_offset_minutes" in saved.failure_message
    assert saved.configuration is None
    assert saved.click_configuration == task.click_configuration
    assert saved.request == task.request


def test_saved_instrument_change_after_click_keeps_click_values(tmp_path):
    project = make_project(tmp_path)
    started = start_search(
        project.root,
        STRATEGY_NAME,
        INSTRUMENT,
        changes={"search": {"directions": ["short"]}},
        run_requested=True,
    )
    task = get_task(project.data_path, started["id"])
    write_json(
        project.root / "configs" / "instruments" / f"{INSTRUMENT}.json",
        {
            "price_scale": 100,
            "tick_size": 0.01,
            "timezone": "America/Sao_Paulo",
            "clock_offset_minutes": 60,
        },
    )
    answer = run_worker_project(project)
    assert answer["tasks"][0]["state"] == "done"
    saved = get_task(project.data_path, task.id)
    assert saved.configuration == task.click_configuration
    assert saved.configuration["instrument"]["price_scale"] == 1
    assert saved.configuration["instrument"]["timezone"] == "UTC"
    assert saved.configuration["instrument"]["clock_offset_minutes"] == 0


def test_queued_task_without_click_configuration_still_runs(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    write_json(
        project.root / "configs" / "search.json",
        {"directions": ["short"], "max_tests_per_round": 5},
    )
    answer = run_worker_project(project)
    assert answer["tasks"][0]["state"] == "done"
    saved = get_task(project.data_path, task.id)
    assert saved.click_configuration is None
    assert saved.request is None
    assert saved.configuration["search"]["directions"] == ["short"]
    rounds = list_rounds(project.data_path, task.id)
    assert len(rounds) == 1
    assert ":short:" in rounds[0].round_key


def test_m5_only_search_runs_14_rounds_without_changing_the_sheet(tmp_path):
    project = make_project(tmp_path)
    sheet_path = (
        project.root / "configs" / "defaults" / "instruments" / f"{INSTRUMENT}.json"
    )
    user_sheet = project.root / "configs" / "instruments" / f"{INSTRUMENT}.json"
    sheet_bytes = sheet_path.read_bytes()
    changes = {
        f"instruments/{INSTRUMENT}": {"timeframes": ["M5"]},
        f"strategies/{STRATEGY_NAME}": {
            "exit_modes": ["opposite_signal", "no_signal_exit", "reverse"]
        },
        "search": {
            "directions": ["long", "short", "both"],
            "stop_types": ["points", "percent"],
            "max_tests_per_round": 5,
        },
    }
    plan = search_plan(project.root, STRATEGY_NAME, INSTRUMENT, changes=changes)
    assert plan.total_rounds == 14
    assert all(item.timeframe == "M5" for item in plan.rounds)
    started = start_search(
        project.root, STRATEGY_NAME, INSTRUMENT, changes=changes, run_requested=True
    )
    assert started["total_rounds"] == 14
    queued = get_task(project.data_path, started["id"])
    assert queued.click_configuration["instrument"]["timeframes"] == ["M5"]
    assert sheet_path.read_bytes() == sheet_bytes
    assert not user_sheet.exists()
    answer = run_worker_project(project)
    assert answer["tasks"][0]["state"] == "done"
    saved = get_task(project.data_path, queued.id)
    assert saved.configuration == queued.click_configuration
    rounds = list_rounds(project.data_path, queued.id)
    assert len(rounds) == 14
    assert all(row.round_key.startswith("M5:") for row in rounds)
    assert sheet_path.read_bytes() == sheet_bytes
    assert not user_sheet.exists()


def test_empty_changes_round_files_match_legacy_task_byte_for_byte(tmp_path):
    project = make_project(tmp_path)
    legacy = make_task(project)
    started = start_search(project.root, STRATEGY_NAME, INSTRUMENT)
    clicked = get_task(project.data_path, started["id"])
    assert clicked.request == {
        "strategy": STRATEGY_NAME,
        "instrument": INSTRUMENT,
        "changes": {},
    }
    assert clicked.run_requested is False
    answer = run_worker_project(project)
    assert [item["state"] for item in answer["tasks"]] == ["done", "done"]
    legacy_folder = project.data_path / result_folder(project, legacy.id)
    clicked_folder = project.data_path / result_folder(project, clicked.id)
    legacy_files = tree_hashes(legacy_folder)
    clicked_files = tree_hashes(clicked_folder)
    assert legacy_files
    assert clicked_files == legacy_files
