import os
import subprocess
import sys

import pytest

REAL_RUN_KEY = "Software\\Microsoft\\Windows\\CurrentVersion\\Run"


def _make_link(link, target):
    if os.name == "nt":
        command = ["cmd", "/c", "mklink", "/J", str(link), str(target)]
        if subprocess.run(command, capture_output=True).returncode != 0:
            pytest.fail("directory links are not available")
        return
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.fail("directory links are not available")


def _normalize_key_path(key_path):
    return str(key_path).replace("/", "\\").strip("\\").casefold()


def _is_real_run_path(key_path):
    normalized = _normalize_key_path(key_path)
    real = REAL_RUN_KEY.casefold()
    return normalized == real or normalized.startswith(real + "\\")


@pytest.fixture
def make_link():
    return _make_link


@pytest.fixture(autouse=True)
def guard_real_run_key(monkeypatch):
    if sys.platform != "win32":
        yield
        return
    import winreg

    from strategy_lab.platform import startup

    def reject(key_path, action):
        if _is_real_run_path(key_path):
            raise AssertionError(
                f"Test attempted to {action} the real Windows Run key."
            )

    original_write = startup.write_value
    original_delete = startup.delete_value

    def guarded_write(key_path, value_name, value, system=sys.platform):
        reject(key_path, "write")
        return original_write(key_path, value_name, value, system=system)

    def guarded_delete(key_path, value_name, system=sys.platform):
        reject(key_path, "delete")
        return original_delete(key_path, value_name, system=system)

    monkeypatch.setattr(startup, "write_value", guarded_write)
    monkeypatch.setattr(startup, "delete_value", guarded_delete)
    write_rights = (
        winreg.KEY_SET_VALUE
        | winreg.KEY_CREATE_SUB_KEY
        | winreg.KEY_WRITE
        | winreg.KEY_ALL_ACCESS
    )

    def wrap_open(name):
        original = getattr(winreg, name, None)
        if original is None:
            return

        def wrapped(key, sub_key, *args, **kwargs):
            access = kwargs.get("access", args[1] if len(args) > 1 else winreg.KEY_READ)
            if access & write_rights:
                reject(sub_key, "open for writing")
            return original(key, sub_key, *args, **kwargs)

        monkeypatch.setattr(winreg, name, wrapped)

    def wrap_change(name, action):
        original = getattr(winreg, name, None)
        if original is None:
            return

        def wrapped(key, sub_key, *args, **kwargs):
            reject(sub_key, action)
            return original(key, sub_key, *args, **kwargs)

        monkeypatch.setattr(winreg, name, wrapped)

    wrap_open("OpenKey")
    wrap_open("OpenKeyEx")
    wrap_change("CreateKey", "create")
    wrap_change("CreateKeyEx", "create")
    wrap_change("DeleteKey", "delete")
    wrap_change("DeleteKeyEx", "delete")
    yield
