from strategy_lab.errors import SlabError

TASK_NOT_FOUND_HINT = "List the jobs and use an existing task id."


def task_not_found(task_id: int) -> SlabError:
    return SlabError(
        "task_not_found",
        f"Task {task_id} does not exist.",
        TASK_NOT_FOUND_HINT,
    )


def require_task(transaction, task_id: int) -> None:
    row = transaction.execute("SELECT 1 FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise task_not_found(task_id)
