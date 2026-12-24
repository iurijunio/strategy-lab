import json
import platform
import sqlite3
from pathlib import Path

import pytest

import strategy_lab.cli.doctor_command as doctor_command
import strategy_lab.cli.main as cli_main
from strategy_lab.errors import SlabError
from strategy_lab.platform import hardware

USER_FILE = "configs/device.json"


def test_doctor_success_with_real_checks(project, run, monkeypatch):
    monkeypatch.setattr(hardware, "available_cores", lambda: 8)
    monkeypatch.setattr(hardware, "total_memory_bytes", lambda: 16 * 1024**3)
    code, out, err = run(["doctor"], project)
    assert code == 0 and err == ""
    payload = json.loads(out)
    expected_path = (project / "data").resolve()
    assert payload == {
        "status": "ok",
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "data_path": str(expected_path),
        "wal": "ok",
        "available_cores": 8,
        "total_memory_mb": 16384,
        "device_created": True,
        "device": {
            "max_parallel_jobs": {"value": 1, "origin": "factory"},
            "max_memory_mb": {"value": 4096, "origin": "user"},
            "data_path": {"value": "data", "origin": "factory"},
            "cores": {"value": 5, "origin": "user"},
            "signal_cache_mb": {"value": 128, "origin": "factory"},
        },
    }
    assert Path(payload["data_path"]).is_absolute()
    assert expected_path.is_dir()
    assert list(expected_path.iterdir()) == []
    created = (project / "configs" / "device.json").read_text(encoding="utf-8")
    assert json.loads(created) == {"cores": 5, "max_memory_mb": 4096}


def test_doctor_keeps_existing_user_file_and_reports_not_created(
    project, run, write_user, monkeypatch
):
    content = b'{\n  "cores": 2\n}\n'
    path = write_user(project, content)
    monkeypatch.setattr(hardware, "available_cores", lambda: 8)
    monkeypatch.setattr(hardware, "total_memory_bytes", lambda: 16 * 1024**3)
    code, out, err = run(["doctor"], project)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["device_created"] is False
    assert payload["available_cores"] == 8
    assert payload["total_memory_mb"] == 16384
    assert payload["device"]["cores"] == {"value": 2, "origin": "user"}
    assert payload["device"]["max_memory_mb"] == {"value": 1024, "origin": "factory"}
    assert path.read_bytes() == content


def test_doctor_custom_relative_path_with_relative_root(
    project, run, write_user, monkeypatch, tmp_path
):
    write_user(project, json.dumps({"data_path": "custom-data"}))
    monkeypatch.chdir(tmp_path)
    relative_root = Path(project).relative_to(tmp_path)
    code, out, err = run(["doctor"], relative_root)
    assert code == 0 and err == ""
    payload = json.loads(out)
    expected_path = (project / "custom-data").resolve()
    assert payload["status"] == "ok"
    assert payload["wal"] == "ok"
    assert payload["data_path"] == str(expected_path)
    assert Path(payload["data_path"]).is_absolute()
    assert expected_path.is_dir()
    assert list(expected_path.iterdir()) == []


def test_doctor_custom_absolute_path(project, run, write_user, tmp_path):
    absolute = tmp_path / "absolute-data"
    write_user(project, json.dumps({"data_path": str(absolute)}))
    code, out, err = run(["doctor"], project)
    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["status"] == "ok"
    assert payload["data_path"] == str(absolute.resolve())
    assert absolute.is_dir()
    assert list(absolute.iterdir()) == []


def test_doctor_refuses_unsupported_sqlite_before_creating_folder(
    project, run, monkeypatch
):
    def unsupported():
        raise SlabError(
            "sqlite_unsupported",
            "SQLite 3.51.2 is not supported",
            "Run `uv sync` to install the bundled Python with a supported SQLite.",
        )

    monkeypatch.setattr(doctor_command, "check_sqlite_version", unsupported)
    code, out, err = run(["doctor"], project)
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "sqlite_unsupported"
    assert payload["message"] and payload["hint"]
    assert not (project / "data").exists()
    assert not (project / "configs" / "device.json").exists()


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b'{"max_parallel_jobs": 0,', "config_invalid_json"),
        (b'{"max_parallel_jobs": 0}', "config_invalid_value"),
    ],
)
def test_doctor_reports_config_error_before_creating_folder(
    project, run, write_user, content, code
):
    path = write_user(project, content)
    result_code, out, err = run(["doctor"], project)
    assert result_code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == code
    assert payload["file"] == USER_FILE
    assert payload["message"] and payload["hint"]
    assert path.read_bytes() == content
    assert not (project / "data").exists()


def test_doctor_rejects_data_path_that_is_a_file(project, run, write_user):
    data_file = project / "data-file"
    data_file.write_text("not a folder", encoding="utf-8")
    write_user(project, json.dumps({"data_path": "data-file"}))
    code, out, err = run(["doctor"], project)
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "data_path_unusable"
    assert payload["message"] and payload["hint"]
    assert data_file.read_text(encoding="utf-8") == "not a folder"


def test_doctor_rejects_data_path_with_null_character(project, run, write_user):
    write_user(project, json.dumps({"data_path": "bad\x00path"}))
    code, out, err = run(["doctor"], project)
    assert code == 1 and out == ""
    assert json.loads(err)["code"] == "data_path_unusable"


def test_doctor_checks_the_configured_path_before_links_are_followed(
    project, run, monkeypatch
):
    received = []

    def refuse(path):
        received.append(path)
        raise SlabError("data_path_unusable", "refused", "hint")

    def follow_link(self, strict=False):
        return Path(self.anchor) / "followed"

    monkeypatch.setattr(doctor_command, "prepare_data_path", refuse)
    monkeypatch.setattr(Path, "resolve", follow_link)
    code, _, _ = run(["doctor"], project)
    assert code == 1
    assert received == [project / "data"]


def test_doctor_wal_failure_leaves_no_temp_database(project, run, monkeypatch):
    def fail_wal(path):
        raise SlabError(
            "wal_unavailable",
            "WAL check failed: synthetic.",
            "Use a local data folder that supports SQLite WAL.",
        )

    monkeypatch.setattr(doctor_command, "check_wal", fail_wal)
    code, out, err = run(["doctor"], project)
    assert code == 1 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "wal_unavailable"
    assert payload["message"] and payload["hint"]
    data = project / "data"
    assert data.is_dir()
    assert list(data.iterdir()) == []


def test_doctor_rejects_extra_argument(project, run):
    code, out, err = run(["doctor", "extra"], project)
    assert code == 2 and out == ""
    payload = json.loads(err)
    assert payload["code"] == "usage_error"
    assert payload["message"] and payload["hint"]
    assert "usage:" not in err.lower()
    assert not (project / "data").exists()


def test_doctor_help_and_root_help(monkeypatch, run):
    def fail_project_root():
        raise AssertionError("project_root must not be called")

    monkeypatch.setattr(cli_main, "project_root", fail_project_root)
    code, out, err = run(["doctor", "--help"], None)
    assert code == 0 and err == ""
    assert out.lstrip().startswith("usage:")
    assert "Check the device environment." in out
    code, out, err = run(["--help"], None)
    assert code == 0 and err == ""
    assert "doctor" in out
    assert "Check the device environment." in out
