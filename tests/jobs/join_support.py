from pathlib import Path

from job_support import INSTRUMENT, STRATEGY_NAME, result_folder

from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import (
    change_state,
    create_task,
    update_task,
)

ROOT = Path(__file__).resolve().parents[2]
ROUND_KEY = "M1:long:points:stop_multiple:no_signal_exit"
M5_KEY = "M5:long:points:stop_multiple:no_signal_exit"


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def make_summary(round_key=ROUND_KEY):
    return {
        "round_key": round_key,
        "end_reason": "limit",
        "tests": 6,
        "discarded_tests": 0,
        "tests_with_good_region": 0,
        "good_region_count": 0,
        "stored_region_count": 0,
        "lines": 0,
        "lines_to_scan": 0,
        "elapsed_seconds": 0.0,
        "last_find_test": None,
        "regions_evaluated": 0,
        "tests_without_acceptable_region": 6,
        "sharpe_count": 0,
        "sharpe_mean": None,
        "sharpe_variance": None,
        "sharpe_best": None,
        "find_count": 0,
    }


def seed_task_with_joins(
    project,
    timeframes=("M1",),
    *,
    task_state="done",
    folder_file=None,
):
    task = create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        total_rounds=1,
    )
    update_task(project.data_path, task.id, family_timeframes=timeframes)
    keys = {"M1": ROUND_KEY, "M5": M5_KEY}
    for number, timeframe in enumerate(timeframes, start=1):
        key = keys[timeframe]
        start_round(project.data_path, task.id, number, key)
        record_round_result(
            project.data_path,
            task.id,
            number,
            make_summary(key),
            attempt_date="2026-01-10",
            join_timeframe=timeframe,
        )
    if task_state == "done":
        assert change_state(project.data_path, task.id, "queued", "running")
        assert change_state(project.data_path, task.id, "running", "done")
    elif task_state == "paused":
        assert change_state(project.data_path, task.id, "queued", "running")
        assert change_state(project.data_path, task.id, "running", "paused")
    elif task_state == "cancelled":
        assert change_state(project.data_path, task.id, "queued", "cancelled")
    elif task_state == "failed":
        assert change_state(project.data_path, task.id, "queued", "running")
        assert change_state(project.data_path, task.id, "running", "failed")
    if folder_file is not None:
        folder_name = result_folder(project, task.id)
        update_task(project.data_path, task.id, result_folder=folder_name)
        folder = project.data_path / folder_name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "M1").mkdir(exist_ok=True)
        marker = folder / "M1" / "round.lines.parquet"
        marker.write_bytes(b"round-data")
    return task
