import re
import threading
import time
from typing import Any, Callable

from strategy_lab.api.errors import internal_error, log_unhandled_error
from strategy_lab.errors import SlabError

MAX_FINISHED_OPERATIONS = 50
_OPERATION_ID = re.compile(r"op-[1-9][0-9]*")
BUSY_HINT = "Wait for the running operation to finish and try again."


def _operation_not_found() -> SlabError:
    return SlabError(
        "operation_not_found",
        "The operation was not found.",
        "Use the id returned when the import or verification started.",
    )


def _import_running(instrument: str) -> SlabError:
    return SlabError(
        "import_running",
        f"Another operation is already running for instrument '{instrument}'.",
        BUSY_HINT,
    )


class OperationStore:
    def __init__(self, max_finished: int = MAX_FINISHED_OPERATIONS) -> None:
        self._lock = threading.Lock()
        self._counter = time.time_ns() // 1_000_000
        self._items: dict[str, dict[str, Any]] = {}
        self._finished: list[str] = []
        self._active: dict[str, str] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._max_finished = max_finished

    def raise_if_busy(self, instrument: str) -> None:
        with self._lock:
            if instrument in self._active:
                raise _import_running(instrument)

    def start(
        self,
        kind: str,
        instrument: str,
        runner: Callable[[], dict[str, Any]],
    ) -> dict[str, Any]:
        with self._lock:
            if instrument in self._active:
                raise _import_running(instrument)
            self._counter += 1
            operation_id = f"op-{self._counter}"
            item = {
                "id": operation_id,
                "type": kind,
                "instrument": instrument,
                "state": "running",
                "result": None,
                "error": None,
            }
            thread = threading.Thread(
                target=self._run,
                args=(operation_id, instrument, runner),
                name=f"strategy-lab-operation-{operation_id}",
                daemon=True,
            )
            thread.start()
            self._items[operation_id] = item
            self._active[instrument] = operation_id
            self._threads[operation_id] = thread
            return dict(item)

    def get(self, operation_id: str) -> dict[str, Any]:
        with self._lock:
            if (
                not isinstance(operation_id, str)
                or _OPERATION_ID.fullmatch(operation_id) is None
            ):
                raise _operation_not_found()
            item = self._items.get(operation_id)
            if item is None:
                raise _operation_not_found()
            return dict(item)

    def wait(self) -> None:
        with self._lock:
            threads = list(self._threads.values())
        for thread in threads:
            thread.join()

    def _run(
        self,
        operation_id: str,
        instrument: str,
        runner: Callable[[], dict[str, Any]],
    ) -> None:
        try:
            result = runner()
        except SlabError as exc:
            state, error, result = "failed", exc.to_dict(), None
        except Exception as exc:
            log_unhandled_error(exc)
            state, error, result = "failed", internal_error().to_dict(), None
        else:
            state, error = "done", None
        with self._lock:
            item = self._items.get(operation_id)
            if item is not None:
                item["state"] = state
                item["result"] = result
                item["error"] = error
            if self._active.get(instrument) == operation_id:
                del self._active[instrument]
            self._threads.pop(operation_id, None)
            self._finished.append(operation_id)
            self._prune_locked()

    def _prune_locked(self) -> None:
        while len(self._finished) > self._max_finished:
            oldest = self._finished.pop(0)
            item = self._items.get(oldest)
            if item is not None and item["state"] != "running":
                del self._items[oldest]
