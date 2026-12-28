import subprocess
import sys
import time
from pathlib import Path

from job_support import make_project, make_task
from join_support import Quiet, ROOT, seed_task_with_joins

from strategy_lab.jobs.state.worker_lock import worker_session
from strategy_lab.jobs.worker import joins as joins_module
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.queue.family_joins import list_family_joins
from strategy_lab.storage.queue.tasks import get_task
from strategy_lab.storage.queue.task_refs import list_running_join_refs


def test_crash_recovery_fails_running_join_and_keeps_queued_join(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = seed_task_with_joins(project, ("M1", "M5"), folder_file=True)
    folder = project.data_path / get_task(project.data_path, task.id).result_folder
    before_files = sorted(
        path.relative_to(folder).as_posix() for path in folder.rglob("*")
    )
    marker = tmp_path / "join_running"
    script = tmp_path / "join_child.py"
    script.write_text(
        "import sys, time\n"
        "from pathlib import Path\n"
        "from strategy_lab.jobs.worker import joins\n"
        "from strategy_lab.jobs.worker.loop import run_worker\n"
        "marker = Path(sys.argv[2])\n"
        "def blocking(data_path, task_id, timeframe, *, min_equal_trades, cores=1, stop_check=None):\n"
        "    marker.write_text('running', encoding='utf-8')\n"
        "    while True:\n"
        "        time.sleep(0.05)\n"
        "joins.build_families = blocking\n"
        "run_worker(Path(sys.argv[1]), signature='sig')\n",
        encoding="utf-8",
    )
    child = subprocess.Popen(
        [sys.executable, str(script), str(project.root), str(marker)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 30
        while not marker.exists():
            assert time.monotonic() < deadline
            assert child.poll() is None, child.communicate(timeout=5)
            time.sleep(0.02)
        child.kill()
        child.wait(timeout=10)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
    assert list_running_join_refs(project.data_path) == [(task.id, "M1")]
    with worker_session(project.data_path) as recovered:
        assert recovered == []
    rows = {row.timeframe: row for row in list_family_joins(project.data_path, task.id)}
    assert rows["M1"].state == "failed"
    assert rows["M1"].failure_code == "worker_crashed"
    assert rows["M5"].state == "queued"
    assert get_task(project.data_path, task.id).state == "done"
    assert before_files == sorted(
        path.relative_to(folder).as_posix() for path in folder.rglob("*")
    )
    next_task = make_task(project)
    calls = []

    def fake_build(
        data_path, task_id, timeframe, *, min_equal_trades, cores=1, stop_check=None
    ):
        calls.append(timeframe)
        return {"timeframe": timeframe, "lines": 1, "families": 1, "file": ""}

    monkeypatch.setattr(joins_module, "build_families", fake_build)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert calls[0] == "M5"
    rows = {row.timeframe: row for row in list_family_joins(project.data_path, task.id)}
    assert rows["M1"].state == "failed" and rows["M5"].state == "ready"
    assert get_task(project.data_path, next_task.id).state == "done"
    assert next_task.id in {item["id"] for item in answer["tasks"]}
    next_rows = list_family_joins(project.data_path, next_task.id)
    assert len(next_rows) == 1 and next_rows[0].state == "ready"


def test_interrupt_fails_running_and_queued_joins(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = seed_task_with_joins(project, ("M1", "M5"), folder_file=True)
    marker = tmp_path / "join_running"
    script = tmp_path / "join_interrupt.py"
    script.write_text(
        "import _thread, sys, time\n"
        "from pathlib import Path\n"
        "from strategy_lab.errors import SlabError\n"
        "from strategy_lab.jobs.worker import joins\n"
        "from strategy_lab.jobs.worker.loop import run_worker\n"
        "marker = Path(sys.argv[2])\n"
        "def blocking(data_path, task_id, timeframe, *, min_equal_trades, cores=1, stop_check=None):\n"
        "    marker.write_text('running', encoding='utf-8')\n"
        "    while True:\n"
        "        if stop_check is not None:\n"
        "            stop_check()\n"
        "        time.sleep(0.01)\n"
        "joins.build_families = blocking\n"
        "def send_interrupt():\n"
        "    while not marker.exists():\n"
        "        time.sleep(0.01)\n"
        "    _thread.interrupt_main()\n"
        "import threading\n"
        "threading.Thread(target=send_interrupt, daemon=True).start()\n"
        "try:\n"
        "    run_worker(Path(sys.argv[1]), signature='sig')\n"
        "except SlabError as exc:\n"
        "    print(exc.code, flush=True)\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, str(script), str(project.root), str(marker)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "worker_interrupted"
    rows = {row.timeframe: row for row in list_family_joins(project.data_path, task.id)}
    assert rows["M1"].state == "failed"
    assert rows["M1"].failure_code == "worker_interrupted"
    assert rows["M5"].state == "failed"
    assert rows["M5"].failure_code == "worker_interrupted"
    assert get_task(project.data_path, task.id).state == "done"
    next_task = make_task(project)

    def fake_build(
        data_path, task_id, timeframe, *, min_equal_trades, cores=1, stop_check=None
    ):
        return {"timeframe": timeframe, "lines": 1, "families": 1, "file": ""}

    monkeypatch.setattr(joins_module, "build_families", fake_build)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert get_task(project.data_path, next_task.id).state == "done"
    assert next_task.id in {item["id"] for item in answer["tasks"]}
