import threading
import time
from pathlib import Path
from typing import Any, Callable

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.common import data_path_for
from strategy_lab.jobs.state.worker_lock import worker_lock_held
from strategy_lab.jobs.state.worker_process import start_worker
from strategy_lab.storage.database import DATABASE_FILENAME
from strategy_lab.storage.queue.models import now_iso
from strategy_lab.storage.queue.task_refs import list_join_refs, list_task_refs

POLL_SECONDS = 3.0
START_TIMEOUT_SECONDS = 60.0
MAX_FAILURES = 3
LOCK_FREE_CONFIRM_SECONDS = 2.0
WORKER_RUNNING = "worker_running"
WORKER_START_FAILED = "worker_start_failed"
INTERNAL_ERROR = "internal_error"
MOVED_STATES = frozenset({"running", "done", "failed"})
JOIN_STATES = {"ready": "done"}


def _error_code_message(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, SlabError):
        return exc.code, exc.message
    return INTERNAL_ERROR, str(exc) or type(exc).__name__


class QueueWatcher:
    def __init__(
        self,
        root: Path,
        *,
        opener: Callable[[Path], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], str] = now_iso,
        interval: float = POLL_SECONDS,
        start_timeout: float = START_TIMEOUT_SECONDS,
        max_failures: int = MAX_FAILURES,
    ) -> None:
        self._root = Path(root)
        self._opener = start_worker if opener is None else opener
        self._clock = clock
        self._wall_clock = wall_clock
        self._interval = float(interval)
        self._start_timeout = float(start_timeout)
        self._max_failures = int(max_failures)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._own: Any = None
        self._own_started = False
        self._own_started_at: str | None = None
        self._own_opened_at = 0.0
        self._own_snapshot: set[int] = set()
        self._own_progress_seen = False
        self._free_lock_since: float | None = None
        self._failure_streak = 0
        self._last_error: dict[str, str] | None = None
        self._check_error_active = False
        self._known_requested: set[int] = set()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
        self.check()
        self._thread = threading.Thread(
            target=self._loop, name="strategy-lab-queue-watcher", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None:
            thread.join()
        self._thread = None

    def _loop(self) -> None:
        while not self._stop_event.wait(self._interval):
            self.check()

    def check(self, *, restart: bool = False) -> None:
        with self._lock:
            self._check_locked(restart)

    def check_and_state(self, *, restart: bool = False) -> dict[str, Any]:
        with self._lock:
            self._check_locked(restart)
            return self._state_locked()

    def state(self) -> dict[str, Any]:
        with self._lock:
            return self._state_locked()

    def _check_locked(self, restart: bool) -> None:
        try:
            now = self._clock()
            if restart:
                self._failure_streak = 0
            can_open = self._refresh_own_locked(now, allow_timeout=True)
            refs = self._read_refs_locked()
            current = {
                key for key, state, requested in refs if state == "queued" and requested
            }
            if current - self._known_requested:
                self._failure_streak = 0
            self._known_requested = current
            if self._check_error_active:
                self._check_error_active = False
                self._last_error = None
            if not can_open or not current:
                return
            if self._failure_streak >= self._max_failures:
                return
            if self._probe_lock_locked():
                return
            self._open_locked(current, now)
        except Exception as exc:
            self._check_failed_locked(exc)

    def _open_locked(self, requested: set[int], now: float) -> None:
        try:
            handle = self._opener(self._root)
        except SlabError as exc:
            self._record_failure_locked(exc.code, exc.message)
            return
        except Exception as exc:
            self._record_failure_locked(
                WORKER_START_FAILED,
                f"Could not start the worker process: {exc or type(exc).__name__}",
            )
            return
        self._own = handle
        self._own_started = False
        self._own_started_at = None
        self._own_opened_at = now
        self._own_snapshot = set(requested)
        self._own_progress_seen = False
        self._free_lock_since = None
        self._last_error = None
        self._check_error_active = False

    def _refresh_own_locked(self, now: float, *, allow_timeout: bool) -> bool:
        if self._own is None:
            return True
        if self._own.is_alive():
            if not self._own_started:
                if self._snapshot_progress_locked():
                    self._own_progress_seen = True
                if self._snapshot_moved_locked():
                    self._mark_started_locked()
                elif allow_timeout and now - self._own_opened_at >= self._start_timeout:
                    self._timeout_own_locked(now)
            return False
        return self._finish_own_locked()

    def _timeout_own_locked(self, now: float) -> None:
        if not self._own.is_alive():
            self._finish_own_locked()
            return
        if self._probe_lock_locked():
            self._free_lock_since = None
            return
        if self._free_lock_since is None:
            self._free_lock_since = now
            return
        if now - self._free_lock_since < LOCK_FREE_CONFIRM_SECONDS:
            return
        self._own.stop()
        self._clear_own_locked()
        self._record_failure_locked(
            WORKER_START_FAILED,
            f"The worker did not take the worker lock within {self._start_timeout:g} seconds.",
        )

    def _finish_own_locked(self) -> bool:
        ended_with_worker_running = getattr(
            self._own, "ended_with_worker_running", None
        )
        if ended_with_worker_running is not None and ended_with_worker_running():
            self._clear_own_locked()
            return True
        progress = (
            self._snapshot_progress_locked()
            or self._own_started
            or self._own_progress_seen
        )
        result = self._own.exit_result()
        if result is not None and result.get("code") == WORKER_RUNNING:
            self._clear_own_locked()
            return True
        if result is not None:
            self._clear_own_locked()
            if progress:
                self._failure_streak = 0
                return True
            code = str(result.get("code") or INTERNAL_ERROR)
            message = str(result.get("message") or "The worker process ended.")
            self._record_failure_locked(code, message)
            return False
        if progress:
            self._clear_own_locked()
            self._failure_streak = 0
            return True
        held = self._probe_lock_locked()
        self._clear_own_locked()
        if held:
            return True
        self._record_failure_locked(
            WORKER_START_FAILED,
            "The worker ended without taking any queued task.",
        )
        return False

    def _mark_started_locked(self) -> None:
        self._own_started = True
        self._own_started_at = self._wall_clock()
        self._own_progress_seen = True
        self._free_lock_since = None

    def _clear_own_locked(self) -> None:
        self._own = None
        self._own_started = False
        self._own_started_at = None
        self._own_opened_at = 0.0
        self._own_snapshot = set()
        self._own_progress_seen = False
        self._free_lock_since = None

    def _snapshot_progress_locked(self) -> bool:
        if not self._own_snapshot:
            return False
        states = self._task_states_locked()
        return any(states.get(key) != "queued" for key in self._own_snapshot)

    def _snapshot_moved_locked(self) -> bool:
        if not self._own_snapshot:
            return False
        states = self._task_states_locked()
        return any(states.get(key) in MOVED_STATES for key in self._own_snapshot)

    def _task_states_locked(self) -> dict[Any, str]:
        return {key: state for key, state, _ in self._read_refs_locked()}

    def _read_refs_locked(self) -> list[tuple[Any, str, bool]]:
        data_path = data_path_for(self._root, create=False)
        if not (data_path / DATABASE_FILENAME).is_file():
            return []
        refs = [
            (("task", task_id), state, bool(requested))
            for task_id, state, requested in list_task_refs(data_path)
        ]
        for task_id, timeframe, state in list_join_refs(data_path):
            normalized = JOIN_STATES.get(state, state)
            refs.append((("join", task_id, timeframe), normalized, state == "queued"))
        return refs

    def _probe_lock_locked(self) -> bool:
        return worker_lock_held(data_path_for(self._root, create=False))

    def _record_failure_locked(self, code: str, message: str) -> None:
        self._failure_streak += 1
        self._last_error = {"code": code, "message": message}
        self._check_error_active = False

    def _check_failed_locked(self, exc: Exception) -> None:
        if self._own is not None:
            return
        code, message = _error_code_message(exc)
        self._last_error = {"code": code, "message": message}
        self._check_error_active = True

    def _state_locked(self) -> dict[str, Any]:
        try:
            now = self._clock()
            if self._own is not None:
                self._refresh_own_locked(now, allow_timeout=False)
                if self._own is not None:
                    if self._own_started:
                        return self._state_dict("running", self._own_started_at)
                    return self._state_dict("starting", None)
            held = self._probe_lock_locked()
        except Exception as exc:
            return self._error_state_locked(exc)
        return self._state_dict("running" if held else "stopped", None)

    def _state_dict(self, state: str, started_at: str | None) -> dict[str, Any]:
        error = None if self._last_error is None else dict(self._last_error)
        return {"state": state, "started_at": started_at, "last_error": error}

    def _error_state_locked(self, exc: Exception) -> dict[str, Any]:
        if self._own is not None and self._own.is_alive():
            if self._own_started:
                return self._state_dict("running", self._own_started_at)
            return self._state_dict("starting", None)
        code, message = _error_code_message(exc)
        error = {"code": code, "message": message}
        return {"state": "stopped", "started_at": None, "last_error": error}
