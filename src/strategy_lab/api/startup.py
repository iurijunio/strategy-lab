import ntpath
import re
from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.platform import startup as registry
from strategy_lab.platform.startup import (
    ENTRY_MARKER,
    MAX_COMMAND_LENGTH,
    RUN_KEY_PATH,
    VALUE_NAME,
    command_length,
    current_system,
    startup_command,
)

__all__ = [
    "RUN_KEY_PATH",
    "VALUE_NAME",
    "run_startup",
    "startup_command",
]

MARKER_PATTERN = re.compile(r"(?:^|\s)-m\s+" + re.escape(ENTRY_MARKER) + r"(?=\s|$)")


def _location(key_path: str) -> str:
    return f"HKCU\\{key_path}"


def _normalize_command(value: str) -> str:
    return ntpath.normcase(value)


def _state(value: str | None, expected: str) -> str:
    if value is None or command_length(value) > MAX_COMMAND_LENGTH:
        return "broken"
    normalized = _normalize_command(value)
    if normalized == _normalize_command(expected):
        return "on"
    if MARKER_PATTERN.search(normalized):
        return "other_folder"
    return "foreign"


def _command_length_error(length: int) -> SlabError:
    return SlabError(
        "startup_failed",
        f"Startup command is {length} characters; the limit is {MAX_COMMAND_LENGTH}.",
        "Move the project to a shorter folder path and run the command again.",
    )


def _status(
    root: Path,
    key_path: str,
    value_name: str,
    system: str,
) -> dict[str, Any]:
    found, value = registry.read_value(key_path, value_name, system=system)
    expected = startup_command(root, check_exists=False)
    if not found:
        state = "off"
        command = None
    else:
        state = _state(value, expected)
        command = value
    enabled = state == "on"
    return {
        "status": "ok",
        "state": state,
        "enabled": enabled,
        "points_to_project": enabled,
        "command": command,
        "value_name": value_name,
        "location": _location(key_path),
        "applies_at_next_logon": True,
    }


def _on(
    root: Path,
    key_path: str,
    value_name: str,
    system: str,
) -> dict[str, Any]:
    found, current = registry.read_value(key_path, value_name, system=system)
    expected = startup_command(root)
    length = command_length(expected)
    if length > MAX_COMMAND_LENGTH:
        raise _command_length_error(length)
    changed = not (
        found
        and current is not None
        and _normalize_command(current) == _normalize_command(expected)
    )
    if changed:
        registry.write_value(key_path, value_name, expected, system=system)
    return {
        "status": "ok",
        "state": "on",
        "enabled": True,
        "changed": changed,
        "command": expected,
        "value_name": value_name,
        "location": _location(key_path),
        "applies_at_next_logon": True,
    }


def _off(
    key_path: str,
    value_name: str,
    system: str,
) -> dict[str, Any]:
    removed = registry.delete_value(key_path, value_name, system=system)
    return {
        "status": "ok",
        "state": "off",
        "enabled": False,
        "removed": removed,
        "value_name": value_name,
        "location": _location(key_path),
        "applies_at_next_logon": True,
    }


def run_startup(
    root: Path,
    action: str,
    *,
    key_path: str | None = None,
    value_name: str | None = None,
    system: str | None = None,
) -> dict[str, Any]:
    key = RUN_KEY_PATH if key_path is None else key_path
    name = VALUE_NAME if value_name is None else value_name
    current = current_system() if system is None else system
    if action == "status":
        return _status(root, key, name, current)
    if action == "on":
        return _on(root, key, name, current)
    if action == "off":
        return _off(key, name, current)
    raise SlabError(
        "usage_error",
        f"Unknown startup action '{action}'.",
        "Use on, off or status.",
    )
