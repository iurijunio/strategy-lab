import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import IO, Any

from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.platform.data_path import resolve_data_path

API_LOG_NAME = "api.log"
STOP_SECONDS = 30.0


class ApiProcess:
    def __init__(
        self,
        process: subprocess.Popen,
        errors: IO[bytes],
        log_path: Path | None,
        log_offset: int,
    ) -> None:
        self._process = process
        self._errors = errors
        self._log_path = log_path
        self._log_offset = log_offset

    def is_alive(self) -> bool:
        return self._process.poll() is None

    def failure(self) -> dict[str, Any] | None:
        if self.is_alive() or self._errors.closed:
            return None
        self._errors.seek(0)
        return _last_error(self._errors.read()) or _last_error(self._new_log())

    def close(self) -> None:
        if self.is_alive():
            self._stop()
        self._errors.close()

    def _stop(self) -> None:
        stop_signal = signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT
        try:
            self._process.send_signal(stop_signal)
            self._process.wait(timeout=STOP_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            self._process.kill()
            self._process.wait(timeout=STOP_SECONDS)

    def _new_log(self) -> bytes:
        if self._log_path is None:
            return b""
        try:
            raw = self._log_path.read_bytes()
        except OSError:
            return b""
        return raw[self._log_offset :] if len(raw) >= self._log_offset else raw


def open_api(root: Path) -> ApiProcess:
    root_path = Path(root).absolute()
    log_path = _log_path(root_path)
    log_offset = _size(log_path)
    errors = tempfile.TemporaryFile()
    try:
        process = subprocess.Popen(
            [
                str(Path(sys.executable).absolute()),
                "-m",
                "strategy_lab.api_entry",
                str(root_path),
            ],
            cwd=str(root_path),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            **_group_options(),
        )
    except BaseException:
        errors.close()
        raise
    return ApiProcess(process, errors, log_path, log_offset)


def _group_options() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _log_path(root: Path) -> Path | None:
    try:
        device = load_config(root, "device").model
    except SlabError:
        return None
    return resolve_data_path(root, device.data_path) / API_LOG_NAME


def _size(path: Path | None) -> int:
    try:
        return path.stat().st_size if path is not None else 0
    except OSError:
        return 0


def _last_error(raw: bytes) -> dict[str, Any] | None:
    for line in reversed(raw.decode("utf-8", errors="replace").splitlines()):
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        if isinstance(payload, dict) and "code" in payload and "message" in payload:
            return payload
    return None
