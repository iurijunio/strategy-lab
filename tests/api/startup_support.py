import json
import sys
import uuid

import pytest

from strategy_lab.api import startup as api_startup
from strategy_lab.cli.main import main

VALUE = "strategy-lab-api"


def winreg_module():
    if sys.platform != "win32":
        pytest.skip("Windows registry is not available")
    import winreg

    return winreg


def remove_tree(winreg, key_path):
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            key_path,
            0,
            winreg.KEY_READ | winreg.KEY_WRITE,
        ) as key:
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
def injected_key(monkeypatch):
    winreg = winreg_module()
    key_path = rf"Software\strategy-lab-test-{uuid.uuid4().hex}"
    monkeypatch.setattr(api_startup, "RUN_KEY_PATH", key_path)
    yield key_path
    remove_tree(winreg, key_path)


def invoke(capsys, argv, root):
    code = main(argv, root)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def ok(capsys, argv, root):
    code, out, err = invoke(capsys, argv, root)
    assert (code, err) == (0, "")
    return json.loads(out)
