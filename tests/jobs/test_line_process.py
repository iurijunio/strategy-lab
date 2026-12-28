import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from job_support import make_project, make_task
from line_support import Quiet

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage import line_process
from strategy_lab.jobs.manage.line import compute_line
from strategy_lab.jobs.manage.line_process import open_line
from strategy_lab.jobs.prepare.signature import code_signature
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.jobs.manage.results import search_results
from strategy_lab.mining.files.line_ids import format_line_id
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task

ROOT = Path(__file__).resolve().parents[2]


def make_line_search(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    answer = run_worker(
        project.root,
        stream=Quiet(),
        signature=code_signature(),
    )
    assert answer["tasks"][0]["state"] == "done"
    rounds = list_rounds(project.data_path, task.id)
    assert rounds and rounds[0].state == "done"
    folder = project.data_path / get_task(project.data_path, task.id).result_folder
    stored = read_round(folder, rounds[0].round_key)
    assert stored.lines
    return project, task, format_line_id(1, 0)


def test_open_line_child_matches_direct_and_search_results(tmp_path):
    project, task, line_id = make_line_search(tmp_path)
    direct = compute_line(project.root, task.id, line_id)
    child = open_line(project.root, task.id, line_id)
    assert child == direct
    assert child["check"]["code_changed"] is False
    assert child["check"]["result"] == "equal"
    assert child["check"]["stored"] == child["check"]["recomputed"]
    assert len(child["equity"]) == len(child["trades"])
    listing = search_results(project.root, task.id, round_number=1, page_size=100)
    assert child["line"] in listing["lines"]
    json.dumps(child, allow_nan=False)


def test_child_returns_same_slab_error_fields(tmp_path):
    project, task, line_id = make_line_search(tmp_path)
    errors = []
    for call in (
        lambda: compute_line(project.root, 999, line_id),
        lambda: open_line(project.root, 999, line_id),
    ):
        with pytest.raises(SlabError) as info:
            call()
        errors.append(info.value)
    direct, child = errors
    assert child.code == direct.code == "task_not_found"
    assert child.message == direct.message
    assert child.hint == direct.hint
    assert child.to_dict() == direct.to_dict()
    with pytest.raises(SlabError) as info:
        open_line(project.root, task.id, "1-0; import os")
    assert info.value.code == "line_not_found"


def test_strange_paths_still_open(tmp_path):
    project, task, line_id = make_line_search(tmp_path)
    target = tmp_path / "cópia ç & ^ % (proj)"
    shutil.copytree(project.root, target)
    result = open_line(target, task.id, line_id)
    assert result["check"]["result"] == "equal"
    assert result["trades"]


def _interpreter():
    base = line_process._base_interpreter()
    return sys.executable if base is None else str(base)


def test_child_timeout_kills_process_and_releases_slot(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False)
    pid_file = tmp_path / "child.pid"
    script = tmp_path / "sleep_child.py"
    script.write_text(
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "Path(sys.argv[1]).write_text(str(os.getpid()), encoding='utf-8')\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    created = []
    original = subprocess.Popen

    def tracking(*args, **kwargs):
        process = original(*args, **kwargs)
        created.append(process)
        return process

    monkeypatch.setattr(
        line_process,
        "_command",
        lambda root, task_id, line_id: [
            _interpreter(),
            "-I",
            str(script),
            str(pid_file),
        ],
    )
    monkeypatch.setattr(line_process.subprocess, "Popen", tracking)
    started = time.monotonic()
    try:
        with pytest.raises(SlabError) as info:
            open_line(project.root, 1, "1-0", timeout=0.6)
        assert info.value.code == "wait_timeout"
        assert info.value.message and info.value.hint
        assert time.monotonic() - started < 5.0
        assert len(created) == 1
        assert created[0].poll() is not None
        child_pid = int(pid_file.read_text(encoding="utf-8"))
        assert child_pid == created[0].pid
        assert created[0].returncode is not None
        ok_script = "import json; print(json.dumps({'ok': True, 'result': {'ok': 1}}))"
        monkeypatch.setattr(
            line_process,
            "_command",
            lambda root, task_id, line_id: [
                _interpreter(),
                "-I",
                "-c",
                ok_script,
            ],
        )
        assert open_line(project.root, 1, "1-0", timeout=5) == {"ok": 1}
    finally:
        for process in created:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def test_invalid_timeout_fails_instead_of_defaulting(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    with pytest.raises((TypeError, ValueError)):
        open_line(project.root, 1, "1-0", timeout="bad")


def test_child_failure_is_stable_internal_error(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False)
    monkeypatch.setattr(
        line_process,
        "_command",
        lambda root, task_id, line_id: [
            sys.executable,
            "-I",
            "-c",
            "raise SystemExit(3)",
        ],
    )
    with pytest.raises(SlabError) as info:
        open_line(project.root, 1, "1-0", timeout=5)
    assert info.value.code == "internal_error"
    assert info.value.message and info.value.hint


def test_bad_child_output_is_internal_error(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False)
    monkeypatch.setattr(
        line_process,
        "_command",
        lambda root, task_id, line_id: [
            sys.executable,
            "-I",
            "-c",
            "print('not json')",
        ],
    )
    with pytest.raises(SlabError) as info:
        open_line(project.root, 1, "1-0", timeout=5)
    assert info.value.code == "internal_error"


def test_child_output_does_not_deadlock_on_large_text(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False)
    monkeypatch.setattr(
        line_process,
        "_command",
        lambda root, task_id, line_id: [
            sys.executable,
            "-I",
            "-c",
            "import sys; sys.stderr.write('x' * 300000); "
            'print(\'{"ok": true, "result": {"value": 1}}\')',
        ],
    )
    assert open_line(project.root, 1, "1-0", timeout=10) == {"value": 1}


def test_several_openings_run_one_child_at_a_time(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False)
    script = (
        "import json, time; time.sleep(0.4); "
        "print(json.dumps({'ok': True, 'result': {'ok': 1}}))"
    )
    monkeypatch.setattr(
        line_process,
        "_command",
        lambda root, task_id, line_id: [sys.executable, "-I", "-c", script],
    )
    lock = threading.Lock()
    live = []
    peak = [0]
    original = subprocess.Popen

    def tracking(*args, **kwargs):
        result = original(*args, **kwargs)
        with lock:
            live[:] = [item for item in live if item.poll() is None]
            live.append(result)
            peak[0] = max(peak[0], len(live))
        return result

    monkeypatch.setattr(line_process.subprocess, "Popen", tracking)
    answers = []

    def worker():
        answers.append(open_line(project.root, 1, "1-0", timeout=10))

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert answers == [{"ok": 1}] * 3
    assert peak[0] == 1


def test_line_process_imports_no_numba_ribs_or_cli():
    code = (
        "import json, sys\n"
        "import strategy_lab.jobs.manage.line_process\n"
        "bad = sorted(name for name in sys.modules if name in "
        "{'numba', 'llvmlite', 'ribs'} or name.startswith('ribs.') "
        "or name == 'strategy_lab.cli' or name.startswith('strategy_lab.cli.'))\n"
        "print('LIGHT:' + json.dumps(bad))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    marker = [line for line in result.stdout.splitlines() if line.startswith("LIGHT:")]
    assert marker, result.stdout
    assert json.loads(marker[-1][len("LIGHT:") :]) == []
