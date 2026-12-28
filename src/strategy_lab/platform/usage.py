import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import psutil

from strategy_lab.platform.hardware import BYTES_PER_MEGABYTE

MIN_INTERVAL_SECONDS = 1.0
MODULE_PREFIX = "strategy_lab."
GUEST_TIMES = ("guest", "guest_nice")


def is_project_command(command: list[str]) -> bool:
    if not command:
        return False
    folder = os.path.normcase(str(Path(sys.prefix).absolute())) + os.sep
    return os.path.normcase(command[0]).startswith(folder) or any(
        part.startswith(MODULE_PREFIX) for part in command
    )


class UsageMeter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._read_at: float | None = None
        self._seconds: dict[psutil.Process, float] | None = None
        self._device_times: tuple[float, float] | None = None
        self._answer: dict[str, Any] = {}

    def read(self) -> dict[str, Any]:
        with self._lock:
            now = time.monotonic()
            if self._read_at is None or now - self._read_at >= MIN_INTERVAL_SECONDS:
                elapsed = None if self._read_at is None else now - self._read_at
                self._answer = {
                    "project": self._read_project(elapsed),
                    "device": self._read_device(),
                }
                self._read_at = now
            return self._answer

    def _read_project(self, elapsed: float | None) -> dict[str, Any]:
        try:
            return self._project_usage(elapsed)
        except (OSError, psutil.Error):
            self._seconds = None
            return {"memory_mb": None, "cpu_percent": None}

    def _project_usage(self, elapsed: float | None) -> dict[str, Any]:
        seconds = {}
        memory = 0
        for process in psutil.process_iter(["cmdline"]):
            if not is_project_command(process.info["cmdline"] or []):
                continue
            try:
                with process.oneshot():
                    times = process.cpu_times()
                    memory += process.memory_info().rss
            except psutil.Error:
                continue
            seconds[process] = times.user + times.system
        previous, self._seconds = self._seconds, seconds
        percent = None
        if elapsed and previous is not None:
            used = sum(
                value - previous.get(process, 0.0) for process, value in seconds.items()
            )
            percent = _percent(used, elapsed * (psutil.cpu_count() or 1))
        return {"memory_mb": memory // BYTES_PER_MEGABYTE, "cpu_percent": percent}

    def _read_device(self) -> dict[str, Any]:
        used = total = None
        try:
            memory = psutil.virtual_memory()
            used = (memory.total - memory.available) // BYTES_PER_MEGABYTE
            total = memory.total // BYTES_PER_MEGABYTE
        except (OSError, psutil.Error):
            pass
        return {
            "memory_mb": used,
            "total_memory_mb": total,
            "cpu_percent": self._device_percent(),
        }

    def _device_percent(self) -> float | None:
        try:
            times = psutil.cpu_times()._asdict()
        except (OSError, psutil.Error):
            return None
        whole = sum(value for name, value in times.items() if name not in GUEST_TIMES)
        busy = whole - times["idle"] - times.get("iowait", 0.0)
        previous, self._device_times = self._device_times, (busy, whole)
        if previous is None or whole <= previous[1]:
            return None
        return _percent(busy - previous[0], whole - previous[1])


def _percent(part: float, whole: float) -> float:
    return round(min(100.0, max(0.0, 100.0 * part / whole)), 1)
