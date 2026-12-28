from contextlib import contextmanager

import pytest
from job_support import (
    INSTRUMENT,
    STRATEGY_NAME,
    make_project,
    write_json,
)

from strategy_lab.config import lock
from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.start import start_search
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.mining.planning.plan import plan_payload, search_plan
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def run_worker_project(project):
    return run_worker(project.root, stream=Quiet(), signature="sig")


def config_bytes(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted((root / "configs").rglob("*"))
        if path.is_file() and path.name != ".device.lock"
    }


def test_plan_and_start_with_changes_agree_and_store_the_request(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    changes = {
        f"instruments/{INSTRUMENT}": {
            "timeframes": ["M1"],
            "trading_days": ["mon", "tue", "wed", "thu", "fri"],
            "first_entry_time": "09:00",
            "last_entry_time": "10:00",
            "forced_close_time": "10:00",
            "stop_points": {"default": {"from": 100, "to": 200, "step": 100}},
        },
        f"strategies/{STRATEGY_NAME}": {
            "exit_modes": ["no_signal_exit", "opposite_signal"]
        },
        "search": {"directions": ["long", "short"], "max_tests_per_round": 10},
    }
    plan = search_plan(project.root, STRATEGY_NAME, INSTRUMENT, changes=changes)
    payload = plan_payload(plan)
    started = start_search(
        project.root,
        STRATEGY_NAME,
        INSTRUMENT,
        changes=changes,
        run_requested=True,
    )
    assert started["total_rounds"] == plan.total_rounds == payload["total_rounds"] == 4
    assert started["warnings"] == payload["warnings"]
    task = get_task(project.data_path, started["id"])
    assert task.request == {
        "strategy": STRATEGY_NAME,
        "instrument": INSTRUMENT,
        "changes": changes,
    }
    assert task.run_requested is True
    assert task.configuration is None
    assert task.click_configuration["search"]["directions"] == ["long", "short"]
    assert task.click_configuration["search"]["max_tests_per_round"] == 10
    assert task.click_configuration["strategy"]["exit_modes"] == [
        "no_signal_exit",
        "opposite_signal",
    ]
    assert task.click_configuration["instrument"]["last_entry_time"] == "10:00"


def test_search_uses_click_configuration_after_saved_config_changes(tmp_path):
    project = make_project(tmp_path)
    changes = {
        f"strategies/{STRATEGY_NAME}": {"exit_modes": ["no_signal_exit"]},
        "search": {"directions": ["short"], "max_tests_per_round": 5},
    }
    plan = search_plan(project.root, STRATEGY_NAME, INSTRUMENT, changes=changes)
    started = start_search(
        project.root, STRATEGY_NAME, INSTRUMENT, changes=changes, run_requested=True
    )
    queued = get_task(project.data_path, started["id"])
    write_json(
        project.root / "configs" / "search.json",
        {"directions": ["long"], "max_tests_per_round": 50},
    )
    write_json(
        project.root / "configs" / "strategies" / f"{STRATEGY_NAME}.json",
        {"exit_modes": ["no_signal_exit", "opposite_signal"]},
    )
    write_json(
        project.root / "configs" / "instruments" / f"{INSTRUMENT}.json",
        {"stop_points": {"default": {"from": 300, "to": 400, "step": 100}}},
    )
    answer = run_worker_project(project)
    assert answer["tasks"][0]["state"] == "done"
    finished = get_task(project.data_path, queued.id)
    assert finished.configuration == queued.click_configuration
    assert finished.request == queued.request
    rounds = list_rounds(project.data_path, queued.id)
    assert [row.round_key for row in rounds] == [item.key for item in plan.rounds]
    assert all(":short:" in row.round_key for row in rounds)


def test_changes_do_not_alter_any_configuration_file(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    before = config_bytes(project.root)
    user_instrument = project.root / "configs" / "instruments" / f"{INSTRUMENT}.json"
    assert not user_instrument.exists()
    changes = {
        f"instruments/{INSTRUMENT}": {"timeframes": ["M1"]},
        f"strategies/{STRATEGY_NAME}": {"exit_modes": ["no_signal_exit"]},
        "search": {"directions": ["long"], "max_tests_per_round": 5},
    }
    search_plan(project.root, STRATEGY_NAME, INSTRUMENT, changes=changes)
    start_search(project.root, STRATEGY_NAME, INSTRUMENT, changes=changes)
    assert config_bytes(project.root) == before
    assert not user_instrument.exists()
    assert not list((project.root / "configs").rglob("*.tmp"))


def test_plan_and_start_take_the_config_lock_once(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False)
    import strategy_lab.config.search_request as requests
    import strategy_lab.jobs.manage.start as start

    original = requests.config_lock
    events = []

    @contextmanager
    def tracked(root, **kwargs):
        events.append(("enter", kwargs))
        with original(root, **kwargs):
            yield
        events.append(("exit", {}))

    monkeypatch.setattr(requests, "config_lock", tracked)
    monkeypatch.setattr(start, "config_lock", tracked)
    changes = {"search": {"directions": ["short"]}}
    search_plan(project.root, STRATEGY_NAME, INSTRUMENT, changes=changes)
    assert [name for name, _ in events] == ["enter", "exit"]
    assert events[0][1] in ({},)
    events.clear()
    start_search(
        project.root, STRATEGY_NAME, INSTRUMENT, changes=changes, run_requested=True
    )
    assert [name for name, _ in events] == ["enter", "exit"]


def test_plan_reports_configuration_lock_error_as_slab_error(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    path = project.root / "configs" / "instruments"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not a folder", encoding="utf-8")
    with pytest.raises(SlabError) as info:
        search_plan(
            project.root,
            STRATEGY_NAME,
            INSTRUMENT,
            changes={"search": {"directions": ["short"]}},
        )
    assert info.value.code == "internal_error"
    assert str(path / ".device.lock") in info.value.message


def test_plan_waits_for_the_configuration_lock(tmp_path, monkeypatch):
    import threading

    project = make_project(tmp_path, candles=False, marker=False)
    held = threading.Event()
    release = threading.Event()
    monkeypatch.setattr(lock, "LOCK_WAIT_SECONDS", 0.05)

    def hold():
        with lock.config_lock(project.root):
            held.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert held.wait(5)
        with pytest.raises(SlabError) as info:
            search_plan(
                project.root,
                STRATEGY_NAME,
                INSTRUMENT,
                changes={"search": {"directions": ["short"]}},
            )
        assert info.value.code == "device_config_busy"
    finally:
        release.set()
        thread.join(5)
    plan = search_plan(
        project.root,
        STRATEGY_NAME,
        INSTRUMENT,
        changes={"search": {"directions": ["short"]}},
    )
    assert plan.rounds[0].direction == "short"
