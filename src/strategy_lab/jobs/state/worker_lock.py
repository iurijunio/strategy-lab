from contextlib import ExitStack, contextmanager
from pathlib import Path
from collections.abc import Iterator
import time

from strategy_lab.errors import SlabError
from strategy_lab.jobs.state.control import settle_running
from strategy_lab.mining.files.result_folder import resolve_task_folder
from strategy_lab.mining.files.round_files import remove_round_leftovers
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.models import Task
from strategy_lab.storage.queue.tasks import list_tasks

WORKER_LOCK_NAME = "worker.lock"
WORKER_RUNNING_HINT = "Wait for the running worker to finish and try again."
WORKER_CRASH_CODE = "worker_crashed"
WORKER_CRASH_MESSAGE = "The worker process ended while this task was running."
LOCK_RETRY_ATTEMPTS = 20
LOCK_RETRY_SECONDS = 0.02


@contextmanager
def _worker_lock(data_path: Path) -> Iterator[None]:
    lock_path = Path(data_path) / WORKER_LOCK_NAME
    stack = ExitStack()
    for attempt in range(LOCK_RETRY_ATTEMPTS):
        try:
            stack.enter_context(
                file_lock(
                    lock_path,
                    code="worker_running",
                    hint=WORKER_RUNNING_HINT,
                )
            )
        except SlabError as exc:
            stack.close()
            if exc.code != "worker_running" or attempt + 1 >= LOCK_RETRY_ATTEMPTS:
                raise
            time.sleep(LOCK_RETRY_SECONDS)
            stack = ExitStack()
            continue
        try:
            yield
        finally:
            stack.close()
        return


@contextmanager
def worker_session(data_path: Path) -> Iterator[list[int]]:
    with _worker_lock(data_path):
        yield _recover_running(data_path)


def recover_under_worker_lock(data_path: Path) -> list[int]:
    with worker_session(data_path) as recovered:
        return recovered


def recover_before_command(data_path: Path) -> tuple[list[int], bool]:
    try:
        return recover_under_worker_lock(data_path), False
    except SlabError as exc:
        if exc.code == "worker_running":
            return [], True
        raise


def _recover_running(data_path: Path) -> list[int]:
    moved = []
    for task in list_tasks(data_path):
        if task.state != "running":
            continue
        if task.pending_request == "cancel":
            result = settle_running(data_path, task.id, "cancelled")
        else:
            result = settle_running(
                data_path,
                task.id,
                "failed",
                failure_code="worker_crashed",
                failure_message=WORKER_CRASH_MESSAGE,
            )
        if result in {"failed", "cancelled"} and task.id not in moved:
            moved.append(task.id)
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
