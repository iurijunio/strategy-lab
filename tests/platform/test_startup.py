import sys
import uuid

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.platform import startup


def _winreg():
    if sys.platform != "win32":
        pytest.skip("Windows registry is not available")
    import winreg

    return winreg


def _remove_tree(winreg, key_path):
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            key_path,
            0,
            winreg.KEY_READ | winreg.KEY_WRITE,
        ) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _remove_tree(winreg, key_path + "\\" + child)
            while True:
                try:
                    name, _, _ = winreg.EnumValue(key, 0)
                except OSError:
                    break
                winreg.DeleteValue(key, name)
    except FileNotFoundError:
        return
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
    except FileNotFoundError:
        pass


@pytest.fixture
def throwaway_key():
    winreg = _winreg()
    key_path = rf"Software\strategy-lab-test-{uuid.uuid4().hex}"
    yield key_path
    _remove_tree(winreg, key_path)


def test_write_read_delete_value_in_throwaway_key(throwaway_key):
    assert startup.read_value(throwaway_key, "value") == (False, None)
    startup.write_value(throwaway_key, "value", "first command")
    assert startup.read_value(throwaway_key, "value") == (True, "first command")
    startup.write_value(throwaway_key, "value", "second command")
    assert startup.read_value(throwaway_key, "value") == (True, "second command")
    assert startup.delete_value(throwaway_key, "value") is True
    assert startup.read_value(throwaway_key, "value") == (False, None)
    assert startup.delete_value(throwaway_key, "value") is False


def test_missing_key_and_missing_value_read_as_absent(throwaway_key):
    assert startup.read_value(throwaway_key + "\\missing", "value") == (False, None)
    assert startup.delete_value(throwaway_key + "\\missing", "value") is False


def test_non_string_value_is_found_without_text(throwaway_key):
    winreg = _winreg()
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, throwaway_key, 0, winreg.KEY_SET_VALUE
    ) as key:
        winreg.SetValueEx(key, "value", 0, winreg.REG_DWORD, 7)
    assert startup.read_value(throwaway_key, "value") == (True, None)


def test_write_permission_error_becomes_startup_failed(throwaway_key, monkeypatch):
    winreg = _winreg()

    def deny(*args, **kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(winreg, "SetValueEx", deny)
    with pytest.raises(SlabError) as exc_info:
        startup.write_value(throwaway_key, "value", "command")
    assert exc_info.value.code == "startup_failed"
    assert exc_info.value.message and exc_info.value.hint


@pytest.mark.parametrize("system", ["linux", "darwin"])
def test_other_systems_are_refused(throwaway_key, system):
    for call in (
        lambda: startup.read_value(throwaway_key, "value", system=system),
        lambda: startup.write_value(throwaway_key, "value", "x", system=system),
        lambda: startup.delete_value(throwaway_key, "value", system=system),
    ):
        with pytest.raises(SlabError) as exc_info:
            call()
        assert exc_info.value.code == "startup_unsupported"
        assert exc_info.value.message and exc_info.value.hint


@pytest.mark.skipif(sys.platform != "win32", reason="guard is Windows only")
def test_guard_blocks_real_run_key_before_registry(monkeypatch):
    def trap(*args, **kwargs):
        raise RuntimeError("registry was reached")

    monkeypatch.setattr(startup, "_registry", trap)
    with pytest.raises(AssertionError, match="real Windows Run key"):
        startup.write_value(startup.RUN_KEY_PATH, startup.VALUE_NAME, "x")
    with pytest.raises(AssertionError, match="real Windows Run key"):
        startup.delete_value(startup.RUN_KEY_PATH, startup.VALUE_NAME)
