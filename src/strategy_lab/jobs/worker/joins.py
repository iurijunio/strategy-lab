import threading

from strategy_lab.errors import SlabError
from strategy_lab.jobs.state.control import interrupt_error
from strategy_lab.jobs.worker.memory import memory_error
from strategy_lab.mining.families.build import build_families
from strategy_lab.storage.queue.family_joins import (
    claim_join,
    mark_join_failed,
    mark_join_ready,
)


class JoinRunner:
    def __init__(self, context, cores: int, max_memory_mb: int, on_finish=None):
        self.context = context
        self.on_finish = on_finish
        self.cores = cores
        self.max_memory_mb = max_memory_mb
        self._lock = threading.Lock()
        self._thread = None
        self.memory_failure = threading.Event()
        self.memory_bytes = 0

    def active(self) -> bool:
        with self._lock:
            return self._thread is not None

    def reap(self) -> None:
        with self._lock:
            thread = self._thread
        if thread is None or thread.is_alive():
            return
        thread.join()
        with self._lock:
            if self._thread is thread:
                self._thread = None
                self.memory_failure = threading.Event()
                self.memory_bytes = 0

    def start(self, join) -> bool:
        if join.min_equal_trades is None:
            self._fail(join, "internal_error", "Family join has no limit.")
            return False
        claimed = claim_join(
            self.context.data_path,
            join.task_id,
            join.timeframe,
        )
        if claimed is None:
            return False
        with self._lock:
            self.memory_failure = threading.Event()
            self.memory_bytes = 0
            thread = threading.Thread(
                target=self._entry,
                args=(claimed,),
                name=f"join-{claimed.task_id}-{claimed.timeframe}",
                daemon=False,
            )
            self._thread = thread
        thread.start()
        return True

    def fail_over_limit(self, join, memory_bytes: int) -> bool:
        claimed = claim_join(
            self.context.data_path,
            join.task_id,
            join.timeframe,
        )
        if claimed is None:
            return False
        error = memory_error(self.max_memory_mb, memory_bytes)
        self._fail(claimed, error.code, error.message)
        return True

    def request_memory_failure(self, memory_bytes: int) -> bool:
        with self._lock:
            if self._thread is None or self.memory_failure.is_set():
                return False
            self.memory_bytes = int(memory_bytes)
            self.memory_failure.set()
            return True

    def wait(self) -> None:
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join()
        self.reap()

    def _stop_check(self) -> None:
        if self.context.shutdown.is_set():
            raise interrupt_error()
        if self.memory_failure.is_set():
            raise memory_error(self.max_memory_mb, self.memory_bytes)

    def _entry(self, join) -> None:
        try:
            result = build_families(
                self.context.data_path,
                join.task_id,
                join.timeframe,
                min_equal_trades=float(join.min_equal_trades),
                cores=self.cores,
                stop_check=self._stop_check,
            )
            mark_join_ready(
                self.context.data_path,
                join.task_id,
                join.timeframe,
                line_count=int(result["lines"]),
                family_count=int(result["families"]),
                min_equal_trades=float(join.min_equal_trades),
            )
        except SlabError as exc:
            self._fail(join, exc.code, exc.message)
        except BaseException as exc:
            message = str(exc) or type(exc).__name__
            self._fail(join, "internal_error", message)
        finally:
            if self.on_finish is not None:
                self.on_finish()
            self.context.on_change()

    def _fail(self, join, code: str, message: str) -> None:
        mark_join_failed(
            self.context.data_path,
            join.task_id,
            join.timeframe,
            code,
            message,
        )
