import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from startup_support import VALUE, injected_key, invoke, ok, winreg_module

from strategy_lab.api import startup as api_startup
from strategy_lab.platform import startup as platform_startup


def test_command_length_limit_is_260(project, injected_key, monkeypatch, capsys):
    monkeypatch.setattr(
        api_startup, "startup_command", lambda root, **kwargs: "c" * 261
    )
    platform_startup.write_value(injected_key, VALUE, "old value")
    code, out, err = invoke(capsys, ["api", "startup", "on"], project)
    assert code == 1
    assert out == ""
    payload = json.loads(err)
    assert payload["code"] == "startup_failed"
    assert "261" in payload["message"]
    assert "260" in payload["message"]
    assert "shorter" in payload["hint"].lower()
    assert platform_startup.read_value(injected_key, VALUE) == (True, "old value")

    monkeypatch.setattr(
        api_startup, "startup_command", lambda root, **kwargs: "c" * 260
    )
    accepted = ok(capsys, ["api", "startup", "on"], project)
    assert accepted["state"] == "on"
    assert accepted["changed"] is True
    assert accepted["command"] == "c" * 260
    assert platform_startup.read_value(injected_key, VALUE) == (True, "c" * 260)
    status = ok(capsys, ["api", "startup", "status"], project)
    assert status["state"] == "on"
    assert status["command"] == "c" * 260


def test_status_above_limit_is_broken(project, injected_key, capsys):
    long_command = "c" * 261
    platform_startup.write_value(injected_key, VALUE, long_command)
    status = ok(capsys, ["api", "startup", "status"], project)
    assert status["state"] == "broken"
    assert status["enabled"] is False
    assert status["points_to_project"] is False
    assert status["command"] == long_command


def test_case_and_forward_slashes_count_as_on_without_rewrite(
    project, injected_key, capsys
):
    command = ok(capsys, ["api", "startup", "on"], project)["command"]
    for variant in (command.upper(), command.replace("\\", "/")):
        platform_startup.write_value(injected_key, VALUE, variant)
        status = ok(capsys, ["api", "startup", "status"], project)
        assert status["state"] == "on"
        assert status["enabled"] is True
        assert status["points_to_project"] is True
        assert status["command"] == variant
        again = ok(capsys, ["api", "startup", "on"], project)
        assert again["changed"] is False
        assert platform_startup.read_value(injected_key, VALUE) == (True, variant)


def test_embedded_module_name_is_foreign(project, injected_key, capsys):
    command = ok(capsys, ["api", "startup", "on"], project)["command"]
    variants = [
        command.replace("-m strategy_lab.api_entry", "-m my_strategy_lab.api_entry"),
        command.replace("-m strategy_lab.api_entry", "x-m strategy_lab.api_entry"),
        command.replace("-m strategy_lab.api_entry", "-m strategy_lab.api_entry_extra"),
    ]
    for other in variants:
        platform_startup.write_value(injected_key, VALUE, other)
        status = ok(capsys, ["api", "startup", "status"], project)
        assert status["state"] == "foreign"
        assert status["enabled"] is False
        assert status["command"] == other


def test_on_and_off_keep_other_values(project, injected_key, capsys):
    winreg = winreg_module()
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, injected_key, 0, winreg.KEY_SET_VALUE
    ) as key:
        winreg.SetValueEx(key, "other-text", 0, winreg.REG_SZ, "keep me")
        winreg.SetValueEx(key, "other-number", 0, winreg.REG_DWORD, 42)
    ok(capsys, ["api", "startup", "on"], project)
    ok(capsys, ["api", "startup", "off"], project)
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, injected_key, 0, winreg.KEY_QUERY_VALUE
    ) as key:
        assert winreg.QueryValueEx(key, "other-text") == ("keep me", winreg.REG_SZ)
        assert winreg.QueryValueEx(key, "other-number") == (42, winreg.REG_DWORD)


def test_status_works_without_pythonw(
    project, tmp_path, injected_key, monkeypatch, capsys
):
    fake_python = tmp_path / "python" / "python.exe"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(fake_python))
    platform_startup.write_value(injected_key, VALUE, "C:\\Windows\\notepad.exe")
    status = ok(capsys, ["api", "startup", "status"], project)
    assert status["state"] == "foreign"
    assert status["enabled"] is False
    assert status["command"] == "C:\\Windows\\notepad.exe"


def test_limit_counts_utf16_code_units(project, injected_key, monkeypatch, capsys):
    emoji = "\U0001f600"
    accepted_command = emoji * 130
    assert len(accepted_command) == 130
    monkeypatch.setattr(
        api_startup, "startup_command", lambda root, **kwargs: accepted_command
    )
    accepted = ok(capsys, ["api", "startup", "on"], project)
    assert accepted["command"] == accepted_command
    status = ok(capsys, ["api", "startup", "status"], project)
    assert status["state"] == "on"

    refused_command = emoji * 130 + "x"
    assert len(refused_command) == 131
    monkeypatch.setattr(
        api_startup, "startup_command", lambda root, **kwargs: refused_command
    )
    platform_startup.write_value(injected_key, VALUE, "old")
    code, out, err = invoke(capsys, ["api", "startup", "on"], project)
    assert code == 1
    assert out == ""
    payload = json.loads(err)
    assert payload["code"] == "startup_failed"
    assert "261" in payload["message"]
    assert "260" in payload["message"]
    assert platform_startup.read_value(injected_key, VALUE) == (True, "old")

    platform_startup.write_value(injected_key, VALUE, refused_command)
    status = ok(capsys, ["api", "startup", "status"], project)
    assert status["state"] == "broken"
    assert status["command"] == refused_command


def test_sharp_s_folders_are_not_equal(tmp_path, injected_key):
    first_root = tmp_path / "straße"
    second_root = tmp_path / "strasse"
    first_root.mkdir()
    second_root.mkdir()
    first = api_startup.run_startup(first_root, "on")
    assert first["state"] == "on"
    second_status = api_startup.run_startup(second_root, "status")
    assert second_status["state"] == "other_folder"
    assert second_status["enabled"] is False
    assert second_status["points_to_project"] is False
    updated = api_startup.run_startup(second_root, "on")
    assert updated["changed"] is True
