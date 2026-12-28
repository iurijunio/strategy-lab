import subprocess
import sys
from pathlib import Path

from strategy_lab.errors import SlabError

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "strategy-lab-api"
ENTRY_MARKER = "strategy_lab.api_entry"
MAX_COMMAND_LENGTH = 260
UNSUPPORTED_HINT = "Run this command on a Windows PC."
FAILED_HINT = "Check the Windows registry permissions for this user."


def current_system() -> str:
    return sys.platform


def command_length(value: str) -> int:
    return sum(1 if ord(char) <= 0xFFFF else 2 for char in value)


def startup_command(
    root: Path,
    *,
    executable: str | Path | None = None,
    check_exists: bool = True,
) -> str:
    python = Path(sys.executable if executable is None else executable).absolute()
    pythonw = python.with_name("pythonw.exe")
    if check_exists and not pythonw.is_file():
        raise SlabError(
            "startup_failed",
            f"pythonw.exe was not found beside {python}.",
            "Run the command through the project environment created by uv sync.",
        )
    return subprocess.list2cmdline(
        [
            str(pythonw),
            "-m",
            ENTRY_MARKER,
            str(Path(root).resolve()),
        ]
    )


def _registry(system: str):
    if not system.startswith("win"):
        raise SlabError(
            "startup_unsupported",
            "Automatic API startup is only available on Windows.",
            UNSUPPORTED_HINT,
        )
    import winreg

    return winreg


def _failed(action: str, exc: Exception) -> SlabError:
    return SlabError(
        "startup_failed",
        f"Could not {action} the API startup value: {exc}",
        FAILED_HINT,
    )


def read_value(
    key_path: str,
    value_name: str,
    system: str = sys.platform,
) -> tuple[bool, str | None]:
    winreg = _registry(system)
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_QUERY_VALUE
        ) as key:
            try:
                data, kind = winreg.QueryValueEx(key, value_name)
            except FileNotFoundError:
                return False, None
    except FileNotFoundError:
        return False, None
    except OSError as exc:
        raise _failed("read", exc) from None
    if kind != winreg.REG_SZ or not isinstance(data, str):
        return True, None
    return True, data


def write_value(
    key_path: str,
    value_name: str,
    value: str,
    system: str = sys.platform,
) -> None:
    winreg = _registry(system)
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, value)
    except OSError as exc:
        raise _failed("write", exc) from None


def delete_value(
    key_path: str,
    value_name: str,
    system: str = sys.platform,
) -> bool:
    winreg = _registry(system)
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE
        ) as key:
            try:
                winreg.DeleteValue(key, value_name)
                return True
            except FileNotFoundError:
                return False
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise _failed("remove", exc) from None
