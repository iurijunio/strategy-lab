import threading
import time

from job_support import make_project, make_task, result_folder, tree_hashes

from strategy_lab.jobs.worker import loop as loop_module
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def normalized(summary):
    values = dict(summary)
    values.pop("elapsed_seconds", None)
    return values


def run_parallel_case(tmp_path, max_parallel_jobs, monkeypatch):
    from strategy_lab.mining.search import search_round

    project = make_project(
        tmp_path,
        name=f"parallel-{max_parallel_jobs}",
        device={
            "cores": 2,
            "max_parallel_jobs": max_parallel_jobs,
            "signal_cache_mb": 8,
        },
    )
    tasks = [make_task(project) for _ in range(4)]
    lock = threading.Lock()
    counts = {"active_tests": 0, "max_tests": 0, "active_tasks": 0, "max_tasks": 0}
    original_evaluate = search_round.evaluate_test
    original_run_task = loop_module.run_task

    def tracked_evaluate(prepared, positions):
        with lock:
            counts["active_tests"] += 1
            counts["max_tests"] = max(counts["max_tests"], counts["active_tests"])
        try:
            time.sleep(0.02)
            return original_evaluate(prepared, positions)
        finally:
            with lock:
                counts["active_tests"] -= 1

    def tracked_run_task(context, runtime, task_id):
        with lock:
            counts["active_tasks"] += 1
            counts["max_tasks"] = max(counts["max_tasks"], counts["active_tasks"])
        try:
            return original_run_task(context, runtime, task_id)
        finally:
            with lock:
                counts["active_tasks"] -= 1

    monkeypatch.setattr(search_round, "evaluate_test", tracked_evaluate)
    monkeypatch.setattr(loop_module, "run_task", tracked_run_task)
    pool_creations = {"loop": 0, "search": 0}
    real_loop_pool = loop_module.ThreadPoolExecutor
    real_search_pool = search_round.ThreadPoolExecutor

    def track_loop_pool(*args, **kwargs):
        pool_creations["loop"] += 1
        return real_loop_pool(*args, **kwargs)

    def track_search_pool(*args, **kwargs):
        pool_creations["search"] += 1
        return real_search_pool(*args, **kwargs)

    monkeypatch.setattr(loop_module, "ThreadPoolExecutor", track_loop_pool)
    monkeypatch.setattr(search_round, "ThreadPoolExecutor", track_search_pool)
    from strategy_lab.jobs.worker import runner as runner_module

    original_prepare = runner_module.prepare_task

    def tracked_prepare(*args, **kwargs):
        with lock:
            counts["active_prepare"] = counts.get("active_prepare", 0) + 1
            counts["max_prepare"] = max(
                counts.get("max_prepare", 0), counts["active_prepare"]
            )
        try:
            return original_prepare(*args, **kwargs)
        finally:
            with lock:
                counts["active_prepare"] -= 1

    monkeypatch.setattr(runner_module, "prepare_task", tracked_prepare)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert [item["state"] for item in answer["tasks"]] == ["done"] * 4
    assert counts["max_tests"] <= 2
    assert counts["max_tests"] == 2
    assert counts["max_tasks"] == max_parallel_jobs
    assert counts["max_prepare"] == 1
    assert pool_creations == {"loop": 1, "search": 0}
    return project, tasks


def test_running_tasks_share_one_candle_copy(tmp_path, monkeypatch):
    from strategy_lab.jobs.worker import candles as candles_module
    from worker_support import slow_evaluate

    project = make_project(
        tmp_path,
        name="shared",
        device={"cores": 2, "max_parallel_jobs": 2, "signal_cache_mb": 8},
    )
    first = make_task(project)
    second = make_task(project)
    slow_evaluate(monkeypatch, delay=0.1)
    calls = []
    original = candles_module.read_task_candles

    def read(path, task_id):
        calls.append(task_id)
        return original(path, task_id)

    monkeypatch.setattr(candles_module, "read_task_candles", read)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert [item["state"] for item in answer["tasks"]] == ["done", "done"]
    assert len(calls) == 1
    assert get_task(project.data_path, first.id).state == "done"
    assert get_task(project.data_path, second.id).state == "done"


def test_parallel_jobs_one_and_two_share_pool_and_match_results(tmp_path, monkeypatch):
    one, tasks_one = run_parallel_case(tmp_path, 1, monkeypatch)
    two, tasks_two = run_parallel_case(tmp_path, 2, monkeypatch)
    for left_task, right_task in zip(tasks_one, tasks_two):
        left_rounds = list_rounds(one.data_path, left_task.id)
        right_rounds = list_rounds(two.data_path, right_task.id)
        assert len(left_rounds) == len(right_rounds) == 1
        assert normalized(left_rounds[0].summary) == normalized(right_rounds[0].summary)
        assert tree_hashes(
            one.data_path / result_folder(one, left_task.id)
        ) == tree_hashes(two.data_path / result_folder(two, right_task.id))
