from contextlib import contextmanager

import pytest

from strategy_lab.config import lock
from strategy_lab.errors import SlabError


def test_config_lock_folder_error_becomes_slab_error(factory_root):
    path = factory_root / "configs" / "instruments"
    path.write_text("not a folder", encoding="utf-8")
    with pytest.raises(SlabError) as info:
        with lock.config_lock(factory_root):
            pass
    error = info.value
    assert error.code == "internal_error"
    assert str(factory_root / lock.LOCK_FILE) in error.message
    assert "configs/instruments" in error.hint
    assert "writable" in error.hint.lower()


def test_config_lock_directory_at_lock_file_becomes_slab_error(factory_root):
    path = factory_root / lock.LOCK_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir()
    with pytest.raises(SlabError) as info:
        with lock.config_lock(factory_root):
            pass
    error = info.value
    assert error.code == "internal_error"
    assert str(path) in error.message
    assert "configs/instruments" in error.hint
    assert "writable" in error.hint.lower()


def test_config_lock_keeps_errors_raised_inside_the_block(factory_root):
    with pytest.raises(OSError) as info:
        with lock.config_lock(factory_root):
            raise OSError("inside the lock")
    assert str(info.value) == "inside the lock"
    acquired = False
    with lock.config_lock(factory_root, wait_seconds=0.05):
        acquired = True
    assert acquired


def test_config_lock_default_wait_is_two_seconds(factory_root, monkeypatch):
    seen = []

    @contextmanager
    def fake_file_lock(path, **kwargs):
        seen.append((path, kwargs))
        yield

    monkeypatch.setattr(lock, "file_lock", fake_file_lock)
    with lock.config_lock(factory_root):
        pass
    assert len(seen) == 1
    path, kwargs = seen[0]
    assert path == factory_root / lock.LOCK_FILE
    assert kwargs["code"] == "device_config_busy"
    assert kwargs["hint"] == lock.LOCK_HINT
    assert kwargs["lock_wait"].timeout_seconds == 2.0
    assert kwargs["lock_wait"].poll_seconds == lock.LOCK_RETRY_SECONDS
