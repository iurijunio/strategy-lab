import json
import os
import secrets
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.platform.bounded_log import (
    LOG_LIMIT_BYTES,
    open_log,
    rotate_log,
)
from strategy_lab.platform.data_path import prepare_data_path, resolve_data_path

WORKER_LOG_NAME = "worker.log"
WORKER_LOG_BACKUP_NAME = "worker.log.1"
WORKER_LOG_LIMIT_BYTES = LOG_LIMIT_BYTES
WORKER_RENEW_ENV = "SLAB_WORKER_RENEW"
WORKER_START_FAILED_HINT = (
    "Check that the project folder and data folder are writable and the Python"
    " environment can start the worker."
)
_CHILD_SCRIPT = (
    "import sys\n"
    "from pathlib import Path\n"
    "from strategy_lab.jobs.state.worker_process import _TaggedStream\n"
    "from strategy_lab.platform.bounded_log import open_log\n"
    "log_file = open_log(Path(sys.argv[2]))\n"
    "token = sys.argv[3]\n"
    "sys.stdout = _TaggedStream(log_file, token)\n"
    "sys.stderr = _TaggedStream(log_file, token)\n"
    "from strategy_lab.cli.main import main\n"
    "raise SystemExit(main(['worker'], Path(sys.argv[1])))\n"
)


class _TaggedStream:
    def __init__(self, stream, token: str):
        self._stream = stream
        self._token = token
        self._buffer = ""

    def write(self, text: str) -> int:
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            self._stream.write(_tag_line(line, self._token) + "\n")
        return len(text)

    def flush(self) -> None:
        if self._buffer:
            self._stream.write(_tag_line(self._buffer, self._token))
            self._buffer = ""
        self._stream.flush()


def _tag_line(line: str, token: str) -> str:
    stripped = line.strip()
    if not stripped.startswith("{"):
        return line
    try:
        payload = json.loads(stripped)
    except ValueError:
        return line
    if not isinstance(payload, dict):
        return line
    if "code" not in payload:
        return line
    payload["worker_token"] = token
    return json.dumps(payload, ensure_ascii=True)


@dataclass
class WorkerProcess:
    process: subprocess.Popen
    log_path: Path
    token: str

    @property
    def pid(self) -> int:
        return self.process.pid

    def is_alive(self) -> bool:
        return self.process.poll() is None

    def ended_with_worker_running(self) -> bool:
        returncode = self.process.poll()
        if returncode is None or returncode == 0:
            return False
        payload = _own_payload(self.log_path, self.token)
        return payload is not None and payload.get("code") == "worker_running"

    def exit_result(self) -> dict[str, str] | None:
        returncode = self.process.poll()
        if returncode is None or returncode == 0:
            return None
        payload = _own_payload(self.log_path, self.token)
        if payload is not None and payload.get("code") == "worker_running":
            return None
        if (
            payload is not None
            and isinstance(payload.get("code"), str)
            and isinstance(payload.get("message"), str)
        ):
            return {"code": payload["code"], "message": payload["message"]}
        return {
            "code": "internal_error",
            "message": f"Worker process exited with code {returncode}.",
        }

    def stop(self) -> None:
        if self.process.poll() is not None:
            return
        self.process.kill()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass


def start_worker(root: Path) -> WorkerProcess:
    root_path = Path(root).absolute()
    try:
        data_path = _data_path(root_path)
        log_path = _rotate_log(data_path)
        token = secrets.token_hex(16)
        with open(log_path, "ab") as log_file:
            environment = os.environ.copy()
            environment[WORKER_RENEW_ENV] = "1"
            process = subprocess.Popen(
                _command(root_path, log_path, token),
                cwd=str(root_path),
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=log_file,
                **_process_options(),
            )
    except SlabError as exc:
        raise _start_failed(exc.message) from None
    except (OSError, ValueError) as exc:
        raise _start_failed(str(exc)) from None
    return WorkerProcess(process, log_path, token)


def _data_path(root: Path) -> Path:
    device = load_config(root, "device").model
    resolved = resolve_data_path(root, device.data_path)
    return prepare_data_path(resolved)


def _rotate_log(data_path: Path) -> Path:
    log_path = Path(data_path) / WORKER_LOG_NAME
    backup_path = Path(data_path) / WORKER_LOG_BACKUP_NAME
    rotate_log(log_path, backup_path, WORKER_LOG_LIMIT_BYTES)
    return log_path


def _command(root: Path, log_path: Path, token: str) -> list[str]:
    executable = sys.executable
    if not executable:
        raise OSError("Python executable is not available.")
    return [
        str(Path(executable).absolute()),
        "-c",
        _CHILD_SCRIPT,
        str(root),
        str(log_path),
        token,
    ]


def _process_options() -> dict[str, Any]:
    if os.name == "nt":
        return {
            "creationflags": (
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            )
        }
    return {"start_new_session": True}


def _own_payload(log_path: Path, token: str) -> dict | None:
    backup_path = log_path.parent / WORKER_LOG_BACKUP_NAME
    for path in (log_path, backup_path):
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in reversed(raw.splitlines()):
            candidate = line.strip()
            if not candidate.startswith("{"):
                continue
            try:
                payload = json.loads(candidate)
            except ValueError:
                continue
            if isinstance(payload, dict) and payload.get("worker_token") == token:
                return payload
    return None


def _start_failed(reason: str) -> SlabError:
    return SlabError(
        "worker_start_failed",
        f"Could not start the worker process: {reason}",
        WORKER_START_FAILED_HINT,
    )
