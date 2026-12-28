import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from startup_support import VALUE, injected_key, invoke, ok, winreg_module

from strategy_lab.api import startup as api_startup
from strategy_lab.errors import SlabError
from strategy_lab.platform import startup as platform_startup


def test_on_off_status_repeat_and_next_logon_flag(project, injected_key, capsys):
    status = ok(capsys, ["api", "startup", "status"], project)
    assert status["status"] == "ok"
    assert status["state"] == "off"
    assert status["enabled"] is False
    assert status["points_to_project"] is False
    assert status["command"] is None
    assert status["value_name"] == VALUE
    assert status["applies_at_next_logon"] is True
    assert injected_key in status["location"]

    first = ok(capsys, ["api", "startup", "on"], project)
    assert first["state"] == "on"
    assert first["enabled"] is True
    assert first["changed"] is True
    assert first["command"] == api_startup.startup_command(project)
    assert first["applies_at_next_logon"] is True
    assert platform_startup.read_value(injected_key, VALUE) == (True, first["command"])

    winreg = winreg_module()
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, injected_key, 0, winreg.KEY_QUERY_VALUE
    ) as key:
        before = winreg.QueryInfoKey(key)[2]

    second = ok(capsys, ["api", "startup", "on"], project)
    assert second["state"] == "on"
    assert second["changed"] is False
    assert second["command"] == first["command"]
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, injected_key, 0, winreg.KEY_QUERY_VALUE
    ) as key:
        after = winreg.QueryInfoKey(key)[2]
    assert after == before

    status = ok(capsys, ["api", "startup", "status"], project)
    assert status["state"] == "on"
    assert status["enabled"] is True
    assert status["points_to_project"] is True
    assert status["command"] == first["command"]

    off = ok(capsys, ["api", "startup", "off"], project)
    assert off["state"] == "off"
    assert off["enabled"] is False
    assert off["removed"] is True
    assert off["applies_at_next_logon"] is True
    assert platform_startup.read_value(injected_key, VALUE) == (False, None)

    off_again = ok(capsys, ["api", "startup", "off"], project)
    assert off_again["state"] == "off"
    assert off_again["enabled"] is False
    assert off_again["removed"] is False


def test_moved_project_is_other_folder_and_on_updates(
    project, tmp_path, injected_key, capsys
):
    ok(capsys, ["api", "startup", "on"], project)
    moved = tmp_path / "moved project"
    moved.mkdir()
    status = ok(capsys, ["api", "startup", "status"], moved)
    assert status["state"] == "other_folder"
    assert status["enabled"] is False
    assert status["points_to_project"] is False
    assert str(project.resolve()) in status["command"]
    assert status["command"] != api_startup.startup_command(moved)

    updated = ok(capsys, ["api", "startup", "on"], moved)
    assert updated["state"] == "on"
    assert updated["changed"] is True
    assert updated["command"] == api_startup.startup_command(moved)
    assert str(moved.resolve()) in updated["command"]

    old = ok(capsys, ["api", "startup", "status"], project)
    assert old["state"] == "other_folder"
    assert old["enabled"] is False


def test_off_removes_value_from_another_folder(project, tmp_path, injected_key, capsys):
    ok(capsys, ["api", "startup", "on"], project)
    moved = tmp_path / "moved"
    moved.mkdir()
    off = ok(capsys, ["api", "startup", "off"], moved)
    assert off["removed"] is True
    assert platform_startup.read_value(injected_key, VALUE) == (False, None)


def test_foreign_and_broken_values_are_not_on_and_off_removes_them(
    project, injected_key, capsys
):
    platform_startup.write_value(injected_key, VALUE, "C:\\Windows\\notepad.exe")
    status = ok(capsys, ["api", "startup", "status"], project)
    assert status["state"] == "foreign"
    assert status["enabled"] is False
    assert status["points_to_project"] is False
    assert status["command"] == "C:\\Windows\\notepad.exe"
    off = ok(capsys, ["api", "startup", "off"], project)
    assert off["removed"] is True

    winreg = winreg_module()
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, injected_key, 0, winreg.KEY_SET_VALUE
    ) as key:
        winreg.SetValueEx(key, VALUE, 0, winreg.REG_DWORD, 3)
    broken = ok(capsys, ["api", "startup", "status"], project)
    assert broken["state"] == "broken"
    assert broken["enabled"] is False
    assert broken["points_to_project"] is False
    assert broken["command"] is None
    off = ok(capsys, ["api", "startup", "off"], project)
    assert off["removed"] is True
    assert platform_startup.read_value(injected_key, VALUE) == (False, None)


def test_unwritable_key_returns_startup_failed(
    project, injected_key, monkeypatch, capsys
):
    winreg = winreg_module()

    def deny(*args, **kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(winreg, "SetValueEx", deny)
    code, out, err = invoke(capsys, ["api", "startup", "on"], project)
    assert code == 1
    assert out == ""
    payload = json.loads(err)
    assert payload["code"] == "startup_failed"
    assert payload["message"] and payload["hint"]
    assert "Traceback" not in err


@pytest.mark.parametrize("action", ["on", "off", "status"])
def test_other_systems_return_startup_unsupported(project, monkeypatch, capsys, action):
    monkeypatch.setattr(api_startup, "RUN_KEY_PATH", "Software\\strategy-lab-test-x")
    monkeypatch.setattr(sys, "platform", "linux")
    code, out, err = invoke(capsys, ["api", "startup", action], project)
    assert code == 1
    assert out == ""
    payload = json.loads(err)
    assert payload["code"] == "startup_unsupported"
    assert payload["message"] and payload["hint"]
    assert "Traceback" not in err


def test_command_quotes_executable_and_project_with_spaces_and_accents(tmp_path):
    executable = tmp_path / "pasta ç" / "python" / "python.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"")
    executable.with_name("pythonw.exe").write_bytes(b"")
    root = tmp_path / "meu projeto ação"
    command = api_startup.startup_command(root, executable=executable)
    pythonw = executable.with_name("pythonw.exe")
    expected = f'"{pythonw}" -m strategy_lab.api_entry "{root.resolve()}"'
    assert command == expected
    assert "uv run" not in command


def test_command_without_spaces_has_no_extra_quotes(tmp_path):
    executable = tmp_path / "python" / "python.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"")
    executable.with_name("pythonw.exe").write_bytes(b"")
    root = tmp_path / "project"
    command = api_startup.startup_command(root, executable=executable)
    pythonw = executable.with_name("pythonw.exe")
    assert command == f"{pythonw} -m strategy_lab.api_entry {root.resolve()}"


def test_missing_pythonw_returns_startup_failed(tmp_path):
    executable = tmp_path / "python" / "python.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"")
    with pytest.raises(SlabError) as exc_info:
        api_startup.startup_command(tmp_path / "project", executable=executable)
    assert exc_info.value.code == "startup_failed"
    assert exc_info.value.message and exc_info.value.hint
