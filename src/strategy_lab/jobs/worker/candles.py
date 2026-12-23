import gc
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from strategy_lab.errors import SlabError
from strategy_lab.storage.candles.pins import read_task_candles
from strategy_lab.storage.queue.models import Task


@dataclass
class SharedCandles:
    instrument: str
    signature: str
    cut: str
    price_scale: int
    timezone: str
    clock_offset_minutes: int
    candles: Any
    references: int


class CandlePool:
    def __init__(self):
        self._lock = threading.RLock()
        self._entries: dict[tuple[str, str, str], SharedCandles] = {}

    def acquire(
        self, data_path: Path, task: Task
    ) -> tuple[tuple[str, str, str], SharedCandles]:
        signature = task.candle_signature
        cut = task.holdout_cut
        if signature is None or cut is None:
            raise SlabError(
                "internal_error",
                f"Task {task.id} has no pinned candle signature or cut.",
                "Pin the task candles again or start a new task.",
            )
        key = (task.instrument, signature, cut)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                pinned = read_task_candles(data_path, task.id)
                entry = SharedCandles(
                    instrument=task.instrument,
                    signature=signature,
                    cut=cut,
                    price_scale=pinned.price_scale,
                    timezone=pinned.timezone,
                    clock_offset_minutes=pinned.clock_offset_minutes,
                    candles=pinned.candles,
                    references=0,
                )
                self._entries[key] = entry
            entry.references += 1
            return key, entry

    def release(self, key: tuple[str, str, str]) -> None:
        removed = False
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return
            entry.references -= 1
            if entry.references <= 0:
                del self._entries[key]
                removed = True
        if removed:
            gc.collect()

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._entries)

    def references(self, key: tuple[str, str, str]) -> int:
        with self._lock:
            entry = self._entries.get(key)
            return 0 if entry is None else entry.references
