import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from strategy_lab.errors import SlabError

LOCKED_HINT = "Wait for the other import to finish and try again."
IMPORT_WAIT_SECONDS = 300.0
IMPORT_WAIT_POLL_SECONDS = 0.1

if os.name == "nt":
    import msvcrt

    def _acquire(handle: BinaryIO) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

    def _release(handle: BinaryIO) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _acquire(handle: BinaryIO) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _release(handle: BinaryIO) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@dataclass(frozen=True)
class LockWait:
    timeout_seconds: float = IMPORT_WAIT_SECONDS
    poll_seconds: float = IMPORT_WAIT_POLL_SECONDS
    checkpoint: Callable[[], None] | None = None
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


def _acquire_once(handle: BinaryIO) -> bool:
    try:
        _acquire(handle)
        return True
    except (BlockingIOError, PermissionError):
        return False


@contextmanager
def file_lock(
    path: Path,
    code: str = "import_running",
    hint: str = LOCKED_HINT,
    *,
    lock_wait: LockWait | None = None,
) -> Iterator[None]:
    handle = open(path, "a+b")
    try:
        if lock_wait is None:
            if not _acquire_once(handle):
                raise SlabError(
                    code,
                    f"Lock file {path} is held by another process",
                    hint,
                )
        else:
            deadline = lock_wait.clock() + float(lock_wait.timeout_seconds)
            while True:
                if lock_wait.checkpoint is not None:
                    lock_wait.checkpoint()
                if _acquire_once(handle):
                    break
                remaining = deadline - lock_wait.clock()
                if remaining <= 0:
                    raise SlabError(
                        code,
                        f"Lock file {path} is held by another process",
                        hint,
                    )
                lock_wait.sleep(min(float(lock_wait.poll_seconds), remaining))
        try:
            yield
        finally:
            _release(handle)
    finally:
        handle.close()
