from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
import threading
from typing import Any, Callable

from strategy_lab.jobs.worker.candles import CandlePool


@dataclass(frozen=True)
class WorkerContext:
    root: Path
    data_path: Path
    signature: str
    pool: ThreadPoolExecutor
    candles: CandlePool
    signal_cache_mb: int
    max_memory_mb: int
    shutdown: threading.Event
    on_change: Callable[[], None]
    prepare_lock: threading.Lock
    renewal: Any = None
