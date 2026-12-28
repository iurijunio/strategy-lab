import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError

CHILD_MODULE = "strategy_lab.jobs.manage.line_child"
DEFAULT_TIMEOUT_SECONDS = 120.0
_SLOTS = threading.BoundedSemaphore(1)
_BASE_KEYS = ("code", "message", "hint", "file", "field", "line")


def _timeout_error(timeout):
    return SlabError(
        "wait_timeout",
        f"Opening the line took longer than {timeout} seconds.",
        "Try again, close other heavy programs, or run 'slab search line' "
        "from a terminal.",
    )


def _child_failed(message):
    return SlabError(
        "internal_error",
        message,
        "Try again; if it keeps failing, report the command you ran.",
    )


def _reject_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def _error_from_child(payload):
    code = payload.get("code")
    message = payload.get("message")
    hint = payload.get("hint")
    if not (
        isinstance(code, str) and isinstance(message, str) and isinstance(hint, str)
    ):
        raise ValueError("invalid child error fields")
    file = payload.get("file")
    field = payload.get("field")
    line = payload.get("line")
    for name, value in (("file", file), ("field", field)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"invalid child error field {name}")
    if line is not None and type(line) is not int:
        raise ValueError("invalid child error line")
    details = {key: value for key, value in payload.items() if key not in _BASE_KEYS}
    return SlabError(
        code,
        message,
        hint,
        file=file,
        field=field,
        line=line,
        details=details or None,
    )


def _base_interpreter():
    if os.name != "nt":
        return None
    base = getattr(sys, "_base_executable", None)
    if not base:
        return None
    base_path = Path(base).absolute()
    exe_path = Path(sys.executable).absolute()
    if base_path == exe_path or not base_path.is_file():
        return None
    return base_path


def _environment():
    if _base_interpreter() is None:
        return None
    environment = os.environ.copy()
    environment["__PYVENV_LAUNCHER__"] = str(Path(sys.executable).absolute())
    return environment


def _command(root, task_id, line_id):
    base = _base_interpreter()
    executable = sys.executable if base is None else str(base)
    if not executable:
        raise OSError("Python executable is not available.")
    return [
        str(Path(executable).absolute()),
        "-I",
        "-m",
        CHILD_MODULE,
        str(Path(root).absolute()),
        str(int(task_id)),
        str(line_id),
    ]


def _process_options():
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def _stop(process):
    if process.poll() is not None:
        return
    try:
        process.kill()
    except OSError:
        pass
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _parse_output(raw):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("child output is not UTF-8") from None
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError("child output is empty")
    payload = json.loads(lines[-1], parse_constant=_reject_constant)
    if not isinstance(payload, dict):
        raise ValueError("child output is not an object")
    return payload


def _run_child(root, task_id, line_id, remaining, timeout):
    try:
        command = _command(root, task_id, line_id)
    except (OSError, ValueError) as exc:
        raise _child_failed(f"Could not start the line calculation: {exc}") from None
    stdout = tempfile.TemporaryFile()
    stderr = tempfile.TemporaryFile()
    process = None
    try:
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=stdout,
                stderr=stderr,
                env=_environment(),
                close_fds=True,
                **_process_options(),
            )
        except (OSError, ValueError) as exc:
            raise _child_failed(
                f"Could not start the line calculation process: {exc}"
            ) from None
        if process.stdin is not None:
            try:
                os.set_inheritable(process.stdin.fileno(), False)
            except (AttributeError, OSError):
                pass
        try:
            returncode = process.wait(timeout=max(0.0, remaining))
        except subprocess.TimeoutExpired:
            _stop(process)
            raise _timeout_error(timeout) from None
        if returncode != 0:
            raise _child_failed(
                f"The line calculation process exited with code {returncode}."
            )
        stdout.seek(0)
        raw = stdout.read()
        try:
            payload = _parse_output(raw)
        except (UnicodeDecodeError, ValueError) as exc:
            raise _child_failed(f"Invalid line calculation output: {exc}") from None
        if payload.get("ok") is True and isinstance(payload.get("result"), dict):
            return payload["result"]
        if payload.get("ok") is False and isinstance(payload.get("error"), dict):
            try:
                error = _error_from_child(payload["error"])
            except ValueError as exc:
                raise _child_failed(f"Invalid line calculation error: {exc}") from None
            raise error
        raise _child_failed("Invalid line calculation output.")
    finally:
        if process is not None and process.poll() is None:
            _stop(process)
        if process is not None and process.stdin is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        stdout.close()
        stderr.close()


def open_line(
    root: Path,
    task_id: int,
    line_id: str,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    timeout_value = float(timeout)
    if timeout_value != timeout_value or timeout_value <= 0:
        raise _timeout_error(timeout_value)
    deadline = time.monotonic() + timeout_value
    if not _SLOTS.acquire(timeout=timeout_value):
        raise _timeout_error(timeout_value)
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _timeout_error(timeout_value)
        return _run_child(root, task_id, line_id, remaining, timeout_value)
    finally:
        _SLOTS.release()
