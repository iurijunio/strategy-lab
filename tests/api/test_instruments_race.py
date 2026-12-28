import threading

import pytest

from instruments_support import SHEET

import strategy_lab.instruments as instrument_ops
import strategy_lab.jobs.manage.start as start_module
from strategy_lab.config.paths import user_path
from strategy_lab.errors import SlabError
from strategy_lab.platform import file_lock as file_lock_module


def lock_waiter(monkeypatch):
    waiting = threading.Event()
    original = file_lock_module._acquire_once

    def tracked(handle):
        acquired = original(handle)
        if not acquired:
            waiting.set()
        return acquired

    monkeypatch.setattr(file_lock_module, "_acquire_once", tracked)
    return waiting


def run_thread(result, key, func):
    def target():
        try:
            result[key] = func()
        except Exception as exc:
            result[f"{key}_error"] = exc

    thread = threading.Thread(target=target)
    thread.start()
    return thread


def test_search_created_before_delete_lock_wins_and_blocks_delete(project, monkeypatch):
    assert (
        instrument_ops.create_instrument(project, "wdo", SHEET, "win")["instrument"]
        == "wdo"
    )
    entered = threading.Event()
    release = threading.Event()
    real_create_task = start_module.create_task

    def gated_create_task(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return real_create_task(*args, **kwargs)

    monkeypatch.setattr(start_module, "create_task", gated_create_task)
    waiting = lock_waiter(monkeypatch)
    search_result = {}
    search = run_thread(
        search_result,
        "search",
        lambda: start_module.start_search(
            project, "channel_breakout", "wdo", run_requested=False
        ),
    )
    assert entered.wait(10)
    delete_result = {}
    delete = run_thread(
        delete_result,
        "delete",
        lambda: instrument_ops.delete_instrument(project, "wdo"),
    )
    assert waiting.wait(10), "delete did not wait for the configuration lock"
    release.set()
    search.join(10)
    delete.join(10)
    assert not search.is_alive()
    assert not delete.is_alive()
    assert "search_error" not in search_result
    task_id = search_result["search"]["id"]
    error = delete_result["delete_error"]
    assert isinstance(error, SlabError)
    assert error.code == "instrument_in_use"
    assert error.details == {"searches": [task_id]}
    assert user_path(project, "instruments/wdo").is_file()
    strategy = user_path(project, "strategies/channel_breakout")
    assert strategy.is_file()
    assert "wdo" in strategy.read_text(encoding="utf-8")


def test_delete_holding_lock_removes_instrument_and_search_cannot_start(
    project, monkeypatch
):
    assert (
        instrument_ops.create_instrument(project, "wdo", SHEET, "win")["instrument"]
        == "wdo"
    )
    entered = threading.Event()
    release = threading.Event()
    real_delete_sheet = instrument_ops._delete_sheet

    def gated_delete_sheet(root, name):
        entered.set()
        assert release.wait(10)
        return real_delete_sheet(root, name)

    monkeypatch.setattr(instrument_ops, "_delete_sheet", gated_delete_sheet)
    waiting = lock_waiter(monkeypatch)
    delete_result = {}
    delete = run_thread(
        delete_result,
        "delete",
        lambda: instrument_ops.delete_instrument(project, "wdo"),
    )
    assert entered.wait(10)
    search_result = {}
    search = run_thread(
        search_result,
        "search",
        lambda: start_module.start_search(
            project, "channel_breakout", "wdo", run_requested=False
        ),
    )
    assert waiting.wait(10), "search did not wait for the configuration lock"
    release.set()
    delete.join(10)
    search.join(10)
    assert not delete.is_alive()
    assert not search.is_alive()
    assert "delete_error" not in delete_result
    assert delete_result["delete"]["sheet_deleted"] is True
    error = search_result["search_error"]
    assert isinstance(error, SlabError)
    assert error.code == "instrument_not_found"
    assert not user_path(project, "instruments/wdo").exists()
    assert not (project / "data").exists()
