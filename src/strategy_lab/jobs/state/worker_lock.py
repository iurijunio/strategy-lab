from contextlib import contextmanager
from pathlib import Path
from collections.abc import Iterator

from strategy_lab.errors import SlabError
from strategy_lab.jobs.state.control import settle_running
from strategy_lab.mining.files.result_folder import resolve_task_folder
from strategy_lab.mining.files.round_files import remove_round_leftovers
from strategy_lab.platform.file_lock import LockWait, file_lock
from strategy_lab.storage.queue.family_joins import fail_running_joins
from strategy_lab.storage.queue.task_refs import (
    list_running_join_refs,
    list_running_refs,
)
from strategy_lab.storage.queue.tasks import list_tasks

WORKER_LOCK_NAME = "worker.lock"
WORKER_RUNNING_HINT = "Wait for the running worker to finish and try again."
WORKER_CRASH_CODE = "worker_crashed"
WORKER_CRASH_MESSAGE = "The worker process ended while this task was running."
JOIN_CRASH_MESSAGE = "The worker process ended while this family join was running."
WORKER_LOCK_WAIT_SECONDS = 1.0
COMMAND_LOCK_WAIT_SECONDS = 0.4
LOCK_POLL_SECONDS = 0.02


@contextmanager
def _worker_lock(
    data_path: Path,
    wait_seconds: float | None,
) -> Iterator[None]:
    lock_path = Path(data_path) / WORKER_LOCK_NAME
    wait = (
        None
        if wait_seconds is None
        else LockWait(
            timeout_seconds=wait_seconds,
            poll_seconds=LOCK_POLL_SECONDS,
        )
    )
    with file_lock(
        lock_path,
        code="worker_running",
        hint=WORKER_RUNNING_HINT,
        lock_wait=wait,
    ):
        yield


def _recover_with_lock(data_path: Path, wait_seconds: float | None) -> list[int]:
    with _worker_lock(data_path, wait_seconds):
        return _recover_running(data_path)


@contextmanager
def worker_session(data_path: Path) -> Iterator[list[int]]:
    with _worker_lock(data_path, WORKER_LOCK_WAIT_SECONDS):
        yield _recover_running(data_path)


def recover_before_command(data_path: Path) -> tuple[list[int], bool]:
    try:
        return _recover_with_lock(data_path, COMMAND_LOCK_WAIT_SECONDS), False
    except SlabError as exc:
        if exc.code == "worker_running":
            return [], True
        raise


def worker_lock_held(data_path: Path) -> bool:
    lock_path = Path(data_path) / WORKER_LOCK_NAME
    try:
        if not lock_path.exists():
            return False
        with _worker_lock(data_path, 0.0):
            return False
    except SlabError as exc:
        if exc.code == "worker_running":
            return True
        raise
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "internal_error",
            f"Could not use the worker lock file '{lock_path}': {reason}.",
            "Check that the data folder and its worker.lock file are readable and writable.",
        ) from None


def recover_when_polling(data_path: Path) -> None:
    if not list_running_refs(data_path) and not list_running_join_refs(data_path):
        return
    try:
        _recover_with_lock(data_path, None)
    except SlabError as exc:
        if exc.code == "worker_running":
            return
        raise


def _recover_running(data_path: Path) -> list[int]:
    moved = []
    fail_running_joins(data_path, WORKER_CRASH_CODE, JOIN_CRASH_MESSAGE)
    for task_id, state, _ in list_running_refs(data_path):
        if state != "running":
            continue
        result = settle_running(
            data_path,
            task_id,
            "failed",
            failure_code="worker_crashed",
            failure_message=WORKER_CRASH_MESSAGE,
        )
        if result in {"failed", "cancelled"} and task_id not in moved:
            moved.append(task_id)
    return moved


def remove_interrupted_round_leftovers(data_path: Path) -> tuple[Path, ...]:
    removed = []
    for task in list_tasks(data_path):
        if not task.result_folder:
            continue
        folder = resolve_task_folder(data_path, task.id, task.result_folder)
        if folder is None:
            continue
        removed.extend(remove_round_leftovers(folder))
    return tuple(removed)
