from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

from strategy_lab.errors import SlabError
from strategy_lab.platform.file_lock import LockWait, file_lock

LOCK_FILE = Path("configs") / "instruments" / ".device.lock"
LOCK_WAIT_SECONDS = 2.0
LOCK_RETRY_SECONDS = 0.02
LOCK_HINT = "Another process held the configuration lock; wait for it to finish and run the command again."
LOCK_UNAVAILABLE_HINT = "Check that configs/instruments is writable and try again."


@contextmanager
def config_lock(root: Path, *, wait_seconds: float | None = None) -> Iterator[None]:
    path = Path(root) / LOCK_FILE
    timeout = LOCK_WAIT_SECONDS if wait_seconds is None else wait_seconds
    stack = ExitStack()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        stack.enter_context(
            file_lock(
                path,
                code="device_config_busy",
                hint=LOCK_HINT,
                lock_wait=LockWait(
                    timeout_seconds=timeout, poll_seconds=LOCK_RETRY_SECONDS
                ),
            )
        )
    except OSError as exc:
        stack.close()
        raise _lock_error(path, exc) from None
    try:
        yield
    finally:
        stack.close()


def _lock_error(path: Path, exc: OSError) -> SlabError:
    reason = exc.strerror or str(exc)
    return SlabError(
        "internal_error",
        f"Could not use the configuration lock file '{path}': {reason}.",
        LOCK_UNAVAILABLE_HINT,
    )
