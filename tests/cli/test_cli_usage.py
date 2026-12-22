import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import strategy_lab.cli.main as cli_main
from strategy_lab.config.paths import project_root

USAGE_CASES = [
    [],
    ["--bogus"],
    ["bogus"],
    ["conf"],
    ["config"],
    ["config", "--bogus"],
    ["config", "bogus"],
    ["config", "lis"],
    ["config", "--hel"],
    ["config", "list", "extra"],
    ["config", "list", "--bogus"],
    ["config", "show"],
    ["config", "show", "device", "extra"],
    ["config", "show", "--bogus", "device"],
    ["config", "set", "device", "max_parallel_jobs"],
    ["config", "set", "device", "max_parallel_jobs", "4", "extra"],
    ["config", "reset"],
    ["config", "reset", "device", "max_parallel_jobs", "extra"],
    ["config", "schema"],
    ["config", "schema", "device", "extra"],
    ["config", "create"],
    ["config", "create", "strategies/x", "--instrument", "a"],
]


def _snapshot(path: Path) -> dict[str, bytes | None]:
    if not path.exists():
        return {}
    return {
        item.relative_to(path).as_posix(): item.read_bytes() if item.is_file() else None
        for item in sorted(path.rglob("*"))
    }


@pytest.mark.parametrize("argv", USAGE_CASES)
def test_usage_errors_are_json_and_do_not_resolve_root(monkeypatch, run, argv):
    def fail_project_root():
        raise AssertionError("project_root must not be called")

    monkeypatch.setattr(cli_main, "project_root", fail_project_root)
    code, out, err = run(argv, None)
    assert code == 2
    assert out == ""
    payload = json.loads(err)
    assert payload["code"] == "usage_error"
    assert set(payload) == {"code", "message", "hint"}
    assert payload["message"] and payload["hint"]
    assert "usage:" not in err.lower()
    assert "Traceback" not in err


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--help"], "Manage configuration files."),
        (["config", "--help"], "List configuration files."),
        (["config", "--help"], "Show configuration values."),
        (["config", "--help"], "Set a configuration value."),
        (["config", "--help"], "Reset configuration values."),
        (["config", "--help"], "Show the configuration JSON Schema."),
        (["config", "list", "--help"], "List configuration files."),
        (["config", "show", "--help"], "Show configuration values."),
        (["config", "set", "--help"], "Set a configuration value."),
        (["config", "reset", "--help"], "Reset configuration values."),
        (["config", "schema", "--help"], "Show the configuration JSON Schema."),
        (["config", "create", "--help"], "Create strategy ranges for another instrument."),
    ],
)
def test_help_is_plain_text_and_does_not_resolve_root(monkeypatch, run, argv, expected):
    def fail_project_root():
        raise AssertionError("project_root must not be called")

    monkeypatch.setattr(cli_main, "project_root", fail_project_root)
    code, out, err = run(argv, None)
    assert code == 0
    assert err == ""
    assert out.lstrip().startswith("usage:")
    assert expected in out


def test_project_root_runtime_error_becomes_internal_error(monkeypatch, run):
    def fail_root():
        raise RuntimeError("root lookup failed")

    monkeypatch.setattr(cli_main, "project_root", fail_root)
    code, out, err = run(["config", "list"], None)
    assert code == 1
    assert out == ""
    payload = json.loads(err)
    assert payload["code"] == "internal_error"
    assert payload["message"] and payload["hint"]
    assert "Traceback" not in err


def test_handler_exception_becomes_internal_error(monkeypatch, run, project):
    def fail_handler(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(cli_main, "run_config", fail_handler)
    code, out, err = run(["config", "list"], project)
    assert code == 1
    assert out == ""
    payload = json.loads(err)
    assert payload["code"] == "internal_error"
    assert payload["message"] and payload["hint"]
    assert "Traceback" not in err


def test_keyboard_interrupt_not_swallowed(monkeypatch, project):
    def interrupt_root():
        raise KeyboardInterrupt

    monkeypatch.setattr(cli_main, "project_root", interrupt_root)
    with pytest.raises(KeyboardInterrupt):
        cli_main.main(["config", "list"])

    def interrupt_handler(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli_main, "run_config", interrupt_handler)
    with pytest.raises(KeyboardInterrupt):
        cli_main.main(["config", "list"], project)


def test_installed_slab_usage_error_does_not_touch_real_configs():
    root = project_root()
    configs = root / "configs"
    before = _snapshot(configs)
    script = Path(sys.executable).with_name("slab.exe" if os.name == "nt" else "slab")
    assert script.exists()
    result = subprocess.run(
        [str(script), "config"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    payload = json.loads(result.stderr)
    assert payload["code"] == "usage_error"
    assert payload["message"] and payload["hint"]
    assert _snapshot(configs) == before
