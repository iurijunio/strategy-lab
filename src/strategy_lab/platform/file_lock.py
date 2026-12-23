import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from strategy_lab.errors import SlabError

LOCKED_HINT = "Wait for the other import to finish and try again."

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


@contextmanager
def file_lock(
    path: Path, code: str = "import_running", hint: str = LOCKED_HINT
) -> Iterator[None]:
    handle = open(path, "a+b")
    try:
        try:
            _acquire(handle)
        except (BlockingIOError, PermissionError) as exc:
            raise SlabError(
                code,
                f"Lock file {path} is held by another process",
                hint,
            ) from exc
        try:
            yield
        finally:
            _release(handle)
    finally:
        handle.close()
