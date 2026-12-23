import subprocess
import sys
import time
from pathlib import Path

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.platform.file_lock import file_lock

HOLDER = (
    "import sys, time\n"
    "from pathlib import Path\n"
    "from strategy_lab.platform.file_lock import file_lock\n"
    "lock = Path(sys.argv[1])\n"
    "ready = Path(sys.argv[2])\n"
    "with file_lock(lock):\n"
    "    ready.write_text('ready', encoding='utf-8')\n"
    "    time.sleep(60)\n"
)


def _start_holder(lock, ready):
    return subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(lock), str(ready)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def _wait_ready(process, ready, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ready.exists():
            return
        if process.poll() is not None:
            detail = process.stderr.read().decode("utf-8", errors="replace")
            raise AssertionError(f"holder exited with {process.returncode}: {detail}")
        time.sleep(0.02)
    raise AssertionError("holder did not acquire the lock in time")


def _wait_free(lock, timeout=10.0):
    deadline = time.monotonic() + timeout
    while True:
        try:
            with file_lock(lock):
                return
        except SlabError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def _stop(process):
    if process.poll() is None:
        process.kill()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    if process.stderr is not None and not process.stderr.closed:
        process.stderr.close()


def test_lock_acquires_and_releases(tmp_path):
    lock = tmp_path / "import.lock"
    with file_lock(lock):
        assert lock.exists()
    assert lock.exists()
    with file_lock(lock):
        pass


def test_custom_code_and_hint_are_used(tmp_path):
    lock = tmp_path / "worker.lock"
    ready = tmp_path / "ready"
    process = _start_holder(lock, ready)
    try:
        _wait_ready(process, ready)
        with pytest.raises(SlabError) as exc_info:
            with file_lock(lock, code="worker_running", hint="Custom hint."):
                pass
        assert exc_info.value.code == "worker_running"
        assert exc_info.value.hint == "Custom hint."
    finally:
        _stop(process)


def test_lock_released_after_body_raises(tmp_path):
    lock = tmp_path / "import.lock"
    with pytest.raises(RuntimeError):
        with file_lock(lock):
            raise RuntimeError("boom")
    with file_lock(lock):
        pass


def test_second_process_is_refused(tmp_path):
    lock = tmp_path / "import.lock"
    ready = tmp_path / "ready"
    process = _start_holder(lock, ready)
    try:
        _wait_ready(process, ready)
        with pytest.raises(SlabError) as exc_info:
            with file_lock(lock):
                pass
        assert exc_info.value.code == "import_running"
    finally:
        _stop(process)


def test_killing_holder_releases_lock(tmp_path):
    lock = tmp_path / "import.lock"
    ready = tmp_path / "ready"
    process = _start_holder(lock, ready)
    try:
        _wait_ready(process, ready)
        process.kill()
        process.wait(timeout=5)
        _wait_free(lock)
    finally:
        _stop(process)
