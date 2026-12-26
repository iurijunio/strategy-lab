from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from strategy_lab.platform.file_lock import LockWait, file_lock

LOCK_FILE = Path("configs") / "instruments" / ".device.lock"
LOCK_WAIT_SECONDS = 2.0
LOCK_RETRY_SECONDS = 0.02
LOCK_HINT = "Another process held the configuration lock; wait for it to finish and run the command again."


@contextmanager
def config_lock(root: Path, *, wait_seconds: float | None = None) -> Iterator[None]:
    path = Path(root) / LOCK_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    timeout = LOCK_WAIT_SECONDS if wait_seconds is None else wait_seconds
    with file_lock(
        path,
        code="device_config_busy",
        hint=LOCK_HINT,
        lock_wait=LockWait(timeout_seconds=timeout, poll_seconds=LOCK_RETRY_SECONDS),
    ):
        yield
