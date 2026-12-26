import json
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

import pytest

import strategy_lab.config.create as create_module
import strategy_lab.config.store as store
from strategy_lab.config import commands, lock
from strategy_lab.config.paths import project_root, user_path
from strategy_lab.errors import SlabError

CHILD = """
import json, sys, time
from pathlib import Path
from strategy_lab.config.commands import patch_config, reset_config
root = Path(sys.argv[1])
sync = Path(sys.argv[2])
label = sys.argv[3]
mode = sys.argv[4]
arg = json.loads(sys.argv[5])
rounds = int(sys.argv[6])
for index in range(rounds):
    (sync / f"ready-{index}-{label}").write_text("1", encoding="utf-8")
    while not (sync / f"go-{index}").exists():
        time.sleep(0.001)
    if mode == "patch":
        patch_config(root, "device", arg)
    else:
        reset_config(root, "device", arg)
    (sync / f"done-{index}-{label}").write_text("1", encoding="utf-8")
"""


def wait_for(paths, processes, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if all(path.exists() for path in paths):
            return
        for process in processes:
            code = process.poll()
            if code is not None and code != 0:
                raise AssertionError(f"child exited early: {process.stderr.read()}")
        time.sleep(0.005)
    raise AssertionError("children did not reach the barrier")


def run_race(tmp_path, factory_root, rounds, left, right, before_round, check_round):
    root = tmp_path / "race"
    shutil.copytree(
        factory_root / "configs" / "defaults", root / "configs" / "defaults"
    )
    sync = tmp_path / "sync"
    sync.mkdir()
    processes = []
    labels = [left[0], right[0]]
    try:
        for label, mode, arg in (left, right):
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-c",
                        CHILD,
                        str(root),
                        str(sync),
                        label,
                        mode,
                        json.dumps(arg),
                        str(rounds),
                    ],
                    cwd=project_root(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
            )
        for index in range(rounds):
            wait_for([sync / f"ready-{index}-{label}" for label in labels], processes)
            before_round(root)
            (sync / f"go-{index}").write_text("1", encoding="utf-8")
            wait_for([sync / f"done-{index}-{label}" for label in labels], processes)
            check_round(root)
        for process in processes:
            out, err = process.communicate(timeout=30)
            assert process.returncode == 0, err
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def test_busy_config_lock_returns_stable_error(factory_root, monkeypatch):
    started = threading.Event()
    release = threading.Event()

    def hold():
        with lock.config_lock(factory_root):
            started.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert started.wait(5)
        monkeypatch.setattr(lock, "LOCK_WAIT_SECONDS", 0.05)
        with pytest.raises(SlabError) as info:
            commands.patch_config(factory_root, "device", {"max_parallel_jobs": 4})
        assert info.value.code == "device_config_busy"
        assert info.value.hint == (
            "Another process held the configuration lock; "
            "wait for it to finish and run the command again."
        )
        assert not user_path(factory_root, "device").exists()
    finally:
        release.set()
        thread.join(5)


def test_patch_waits_and_validates_after_concurrent_writer(factory_root, monkeypatch):
    original = lock.config_lock
    entered = threading.Event()

    @contextmanager
    def tracked(root, **kwargs):
        entered.set()
        with original(root, **kwargs):
            yield

    monkeypatch.setattr(store, "config_lock", tracked)
    result = {}

    def run_patch():
        try:
            result["payload"] = commands.patch_config(
                factory_root, "instruments/win", {"last_entry_time": "19:00"}
            )
        except Exception as exc:
            result["error"] = exc

    with original(factory_root):
        thread = threading.Thread(target=run_patch)
        thread.start()
        deadline = time.monotonic() + 5
        while thread.is_alive() and not entered.is_set():
            assert time.monotonic() < deadline
            time.sleep(0.001)
        assert entered.is_set()
        path = user_path(factory_root, "instruments/win")
        path.write_text('{\n  "forced_close_time": "20:00"\n}\n', encoding="utf-8")
    thread.join(5)
    assert not thread.is_alive()
    assert "error" not in result, result.get("error")
    data = json.loads(
        user_path(factory_root, "instruments/win").read_text(encoding="utf-8")
    )
    assert data == {"forced_close_time": "20:00", "last_entry_time": "19:00"}
    assert result["payload"]["fields"]["last_entry_time"]["value"] == "19:00"
    assert result["payload"]["fields"]["forced_close_time"]["value"] == "20:00"


def test_create_strategy_config_holds_config_lock(factory_root, monkeypatch):
    source = factory_root / "configs" / "defaults" / "instruments" / "win.json"
    target = factory_root / "configs" / "defaults" / "instruments" / "beta.json"
    target.write_bytes(source.read_bytes())
    original = lock.config_lock
    entered = threading.Event()

    @contextmanager
    def tracked(root, **kwargs):
        entered.set()
        with original(root, **kwargs):
            yield

    monkeypatch.setattr(create_module, "config_lock", tracked)
    result = {}

    def run_create():
        try:
            result["payload"] = commands.create_config(
                factory_root, "strategies/channel_breakout", "beta", "win"
            )
        except Exception as exc:
            result["error"] = exc

    with original(factory_root):
        thread = threading.Thread(target=run_create)
        thread.start()
        deadline = time.monotonic() + 5
        while thread.is_alive() and not entered.is_set():
            assert time.monotonic() < deadline
            time.sleep(0.001)
        assert entered.is_set()
        assert not user_path(factory_root, "strategies/channel_breakout").exists()
    thread.join(5)
    assert not thread.is_alive()
    assert "error" not in result, result.get("error")
    assert "warning" in result["payload"]
    assert user_path(factory_root, "strategies/channel_breakout").is_file()


def test_lock_file_does_not_appear_in_config_list(factory_root):
    before = [item["name"] for item in commands.list_configs(factory_root)["configs"]]
    commands.patch_config(factory_root, "device", {"max_parallel_jobs": 4})
    assert (factory_root / lock.LOCK_FILE).is_file()
    after = [item["name"] for item in commands.list_configs(factory_root)["configs"]]
    assert after == before
    assert all("lock" not in name for name in after)


def test_two_real_processes_patch_different_fields_keep_both(tmp_path, factory_root):
    def before(root):
        path = user_path(root, "device")
        if path.exists():
            path.unlink()

    def check(root):
        data = json.loads(user_path(root, "device").read_text(encoding="utf-8"))
        assert data == {"max_parallel_jobs": 4, "data_path": "storage"}

    run_race(
        tmp_path,
        factory_root,
        20,
        ("left", "patch", {"max_parallel_jobs": 4}),
        ("right", "patch", {"data_path": "storage"}),
        before,
        check,
    )


def test_reset_of_one_field_racing_patch_keeps_both_effects(tmp_path, factory_root):
    initial = b'{\n  "max_parallel_jobs": 4,\n  "data_path": "storage"\n}\n'

    def before(root):
        user_path(root, "device").write_bytes(initial)

    def check(root):
        data = json.loads(user_path(root, "device").read_text(encoding="utf-8"))
        assert data == {"max_parallel_jobs": 8}

    run_race(
        tmp_path,
        factory_root,
        20,
        ("left", "patch", {"max_parallel_jobs": 8}),
        ("right", "reset", ["data_path"]),
        before,
        check,
    )


def test_whole_file_reset_racing_patch_serializes(tmp_path, factory_root):
    initial = b'{\n  "max_parallel_jobs": 4,\n  "data_path": "storage"\n}\n'

    def before(root):
        user_path(root, "device").write_bytes(initial)

    def check(root):
        path = user_path(root, "device")
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data == {"max_parallel_jobs": 8}

    run_race(
        tmp_path,
        factory_root,
        20,
        ("left", "patch", {"max_parallel_jobs": 8}),
        ("right", "reset", None),
        before,
        check,
    )
