import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from strategy_lab.config.device_create import (
    DEVICE_LOCK_FILE,
    device_values,
    ensure_device_config,
    load_device_auto,
)
from strategy_lab.config.paths import factory_path, project_root, user_path
from strategy_lab.errors import SlabError
from strategy_lab.platform import hardware
from strategy_lab.platform.file_lock import file_lock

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
AUTO_FILE = "configs/defaults/device_auto.json"
USER_FILE = "configs/device.json"
EXPECTED_DEVICE = {"cores": 5, "max_memory_mb": 4096}
CHILD = (
    "import sys, time\n"
    "from pathlib import Path\n"
    "from strategy_lab.config import device_create\n"
    "device_create.hardware.available_cores = lambda: 8\n"
    "device_create.hardware.total_memory_bytes = lambda: 16 * 1024 ** 3\n"
    "ensure_device_config = device_create.ensure_device_config\n"
    "root = Path(sys.argv[1])\n"
    "start = Path(sys.argv[2])\n"
    "ready = Path(sys.argv[3])\n"
    "ready.write_text('ready', encoding='utf-8')\n"
    "while not start.exists():\n"
    "    time.sleep(0.005)\n"
    "print('created' if ensure_device_config(root) else 'existing', flush=True)\n"
)


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def make_root(base: Path, factory=FACTORY, auto=AUTO) -> Path:
    root = base / "project"
    write_json(factory_path(root, "device"), factory)
    if auto is not None:
        write_json(factory_path(root, "device_auto"), auto)
    return root


@pytest.fixture
def fake_machine(monkeypatch):
    values = {"cores": 8, "memory": 16 * 1024**3}
    monkeypatch.setattr(hardware, "available_cores", lambda: values["cores"])
    monkeypatch.setattr(hardware, "total_memory_bytes", lambda: values["memory"])
    return values


def test_factory_auto_values():
    loaded = load_device_auto(project_root())
    assert loaded.cores_fraction == "2/3"
    assert loaded.memory_fraction == "1/4"
    assert loaded.min_cores == 1
    assert loaded.min_memory_mb == 1024


def test_missing_auto_file_is_refused(tmp_path):
    root = make_root(tmp_path, auto=None)
    with pytest.raises(SlabError) as info:
        load_device_auto(root)
    assert info.value.code == "config_not_found"
    assert info.value.file == AUTO_FILE


@pytest.mark.parametrize(
    "auto, code, field",
    [
        (
            {**AUTO, "cores_fraction": "two thirds"},
            "config_invalid_value",
            "cores_fraction",
        ),
        ({**AUTO, "cores_fraction": "0/3"}, "config_invalid_value", "cores_fraction"),
        ({**AUTO, "cores_fraction": "2/0"}, "config_invalid_value", "cores_fraction"),
        ({**AUTO, "memory_fraction": "1.0"}, "config_invalid_value", "memory_fraction"),
        ({**AUTO, "min_cores": 0}, "config_invalid_value", "min_cores"),
        ({**AUTO, "min_cores": True}, "config_invalid_value", "min_cores"),
        ({**AUTO, "min_memory_mb": 0}, "config_invalid_value", "min_memory_mb"),
        ({**AUTO, "extra": 1}, "config_unknown_field", "extra"),
    ],
)
def test_invalid_auto_rules_are_refused(tmp_path, auto, code, field):
    root = make_root(tmp_path, auto=auto)
    with pytest.raises(SlabError) as info:
        load_device_auto(root)
    assert info.value.code == code
    assert info.value.file == AUTO_FILE
    assert info.value.field == field


def test_device_values_use_fractions_and_minimums(tmp_path, fake_machine):
    root = make_root(tmp_path)
    fake_machine["cores"] = 8
    fake_machine["memory"] = 16 * 1024**3
    assert device_values(root) == {"cores": 5, "max_memory_mb": 4096}
    fake_machine["cores"] = 5
    fake_machine["memory"] = 5 * 1024**3
    assert device_values(root) == {"cores": 3, "max_memory_mb": 1280}
    fake_machine["cores"] = 1
    fake_machine["memory"] = 1024**3
    assert device_values(root) == {"cores": 1, "max_memory_mb": 1024}


def test_device_values_read_rules_from_factory_file(tmp_path, fake_machine):
    auto = {
        "cores_fraction": "1/3",
        "memory_fraction": "1/2",
        "min_cores": 4,
        "min_memory_mb": 2048,
    }
    root = make_root(tmp_path, auto=auto)
    fake_machine["cores"] = 9
    fake_machine["memory"] = 8 * 1024**3
    assert device_values(root) == {"cores": 4, "max_memory_mb": 4096}
    high = {**auto, "min_memory_mb": 8192}
    root = make_root(tmp_path / "second", auto=high)
    assert device_values(root) == {"cores": 4, "max_memory_mb": 8192}


def test_ensure_creates_only_two_fields_and_never_rewrites(tmp_path, fake_machine):
    root = make_root(tmp_path)
    path = user_path(root, "device")
    assert ensure_device_config(root) is True
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload == {"cores": 5, "max_memory_mb": 4096}
    assert set(payload) == {"cores", "max_memory_mb"}
    original = path.read_bytes()
    assert original.endswith(b"\n")
    fake_machine["cores"] = 64
    assert ensure_device_config(root) is False
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "content",
    [
        json.dumps(FACTORY).encode("utf-8"),
        b'{"cores": 2}\n',
        b'{"cores": 2',
        b"",
        b"  \n",
        b"\xff\xfe\x00",
    ],
)
def test_existing_user_file_is_never_changed(tmp_path, fake_machine, content):
    root = make_root(tmp_path)
    path = user_path(root, "device")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    assert ensure_device_config(root) is False
    assert path.read_bytes() == content
    files = sorted(p.name for p in (root / "configs").iterdir() if p.is_file())
    assert files == ["device.json"]
    assert not list((root / "configs").rglob("*.tmp"))


def test_existing_user_file_skips_missing_auto_file(tmp_path):
    root = make_root(tmp_path, auto=None)
    path = user_path(root, "device")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"{")
    assert ensure_device_config(root) is False
    assert path.read_bytes() == b"{"


def test_creation_failure_leaves_no_partial_file(tmp_path, fake_machine, monkeypatch):
    root = make_root(tmp_path)

    def fail(fd):
        raise OSError(5, "io error")

    monkeypatch.setattr("strategy_lab.config.files.os.fsync", fail)
    with pytest.raises(SlabError) as info:
        ensure_device_config(root)
    assert info.value.code == "internal_error"
    assert info.value.file == USER_FILE
    assert not user_path(root, "device").exists()
    assert [p.name for p in (root / "configs").iterdir() if p.is_file()] == []
    assert not list((root / "configs").rglob("*.tmp"))


def _wait_ready(processes):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if all(ready.exists() for _, ready in processes):
            return
        for process, _ in processes:
            if process.poll() is not None:
                detail = process.stderr.read()
                raise AssertionError(f"child exited early: {detail}")
        time.sleep(0.01)
    raise AssertionError("children did not become ready")


def test_two_real_processes_create_device_exclusively(tmp_path):
    for index in range(3):
        root = make_root(tmp_path / f"race{index}")
        start = root / "start"
        processes = []
        for slot in range(2):
            ready = root / f"ready{slot}"
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    CHILD,
                    str(root),
                    str(start),
                    str(ready),
                ],
                cwd=project_root(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            processes.append((process, ready))
        try:
            _wait_ready(processes)
            start.write_text("go", encoding="utf-8")
            outputs = []
            for process, _ in processes:
                out, err = process.communicate(timeout=30)
                assert process.returncode == 0, err
                outputs.append(out.strip())
        finally:
            for process, _ in processes:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
        assert sorted(outputs) == ["created", "existing"]
        path = user_path(root, "device")
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload == EXPECTED_DEVICE
        assert set(payload) == {"cores", "max_memory_mb"}
        files = sorted(p.name for p in (root / "configs").iterdir() if p.is_file())
        assert files == ["device.json"]
        assert not list((root / "configs").rglob("*.tmp"))


def test_device_lock_timeout_has_own_code_and_hint(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    lock_path = root / DEVICE_LOCK_FILE
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    holder = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from strategy_lab.platform.file_lock import file_lock\n"
        "with file_lock(Path(sys.argv[1])):\n"
        "    print('ready', flush=True)\n"
        "    time.sleep(1.0)\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", holder, str(lock_path)],
        cwd=project_root(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout.readline().strip() == "ready"
        monkeypatch.setattr("strategy_lab.config.lock.LOCK_WAIT_SECONDS", 0.05)
        with pytest.raises(SlabError) as info:
            ensure_device_config(root)
        assert info.value.code == "device_config_busy"
        assert info.value.hint == (
            "Another process held the configuration lock; "
            "wait for it to finish and run the command again."
        )
        assert "import" not in info.value.hint.lower()
        assert not user_path(root, "device").exists()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)


def test_process_waits_while_another_holds_the_lock(tmp_path):
    root = make_root(tmp_path)
    lock_path = root / DEVICE_LOCK_FILE
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    ready = root / "ready"
    process = None
    try:
        with file_lock(lock_path):
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    CHILD.replace(
                        "while not start.exists():\n    time.sleep(0.005)\n", ""
                    ),
                    str(root),
                    str(root / "unused"),
                    str(ready),
                ],
                cwd=project_root(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            deadline = time.monotonic() + 20
            while not ready.exists() and time.monotonic() < deadline:
                if process.poll() is not None:
                    raise AssertionError(process.stderr.read())
                time.sleep(0.01)
            assert ready.exists()
            time.sleep(0.15)
            assert process.poll() is None
            assert not user_path(root, "device").exists()
        out, err = process.communicate(timeout=30)
        assert process.returncode == 0, err
        assert out.strip() == "created"
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=10)
    assert json.loads(user_path(root, "device").read_text(encoding="utf-8")) == (
        EXPECTED_DEVICE
    )
