import json
import subprocess
import sys
import time
from pathlib import Path

from strategy_lab.config.paths import project_root


def wait_for(predicate, timeout=30.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(interval)
    raise AssertionError("condition was not reached in time")


def slow_evaluate(monkeypatch, delay=0.05):
    from strategy_lab.mining.search import search_round

    original = search_round.evaluate_test

    def slow(prepared, positions):
        time.sleep(delay)
        return original(prepared, positions)

    monkeypatch.setattr(search_round, "evaluate_test", slow)
    return original


def child_script(*, delay=0.0, crash_before_record=False, interrupt=False):
    lines = [
        "import _thread, json, sys, threading, time",
        "from pathlib import Path",
        "from strategy_lab.errors import SlabError",
        "from strategy_lab.jobs.worker.loop import run_worker",
        "from strategy_lab.storage.queue.rounds import list_rounds",
        "from strategy_lab.storage.queue.tasks import list_tasks",
        "root = Path(sys.argv[1])",
        "signature = sys.argv[2]",
    ]
    if delay:
        lines += [
            "from strategy_lab.mining.search import search_round",
            "original = search_round.evaluate_test",
            "def slow(prepared, positions):",
            f"    time.sleep({delay!r})",
            "    return original(prepared, positions)",
            "search_round.evaluate_test = slow",
        ]
    if crash_before_record:
        lines += [
            "from strategy_lab.jobs.worker import runner",
            "def stop_before_record(*args, **kwargs):",
            "    import os",
            "    os._exit(9)",
            "runner.record_round_result = stop_before_record",
        ]
    if interrupt:
        lines += [
            "def wait_round():",
            "    while True:",
            "        tasks = [t for t in list_tasks(root / 'data') if t.state == 'running']",
            "        if tasks and any(r.state == 'running' for r in list_rounds(root / 'data', tasks[0].id)):",
            "            time.sleep(0.15)",
            "            _thread.interrupt_main()",
            "            return",
            "        time.sleep(0.02)",
            "threading.Thread(target=wait_round, daemon=True).start()",
        ]
    lines += [
        "try:",
        "    answer = run_worker(root, signature=signature)",
        "    print(json.dumps({'ok': True, 'answer': answer}), flush=True)",
        "except SlabError as exc:",
        "    print(json.dumps({'ok': False, 'code': exc.code, 'message': exc.message}), flush=True)",
    ]
    return "\n".join(lines) + "\n"


def start_child(tmp_path, name, root, signature, **options):
    script = tmp_path / f"{name}.py"
    script.write_text(child_script(**options), encoding="utf-8")
    return subprocess.Popen(
        [sys.executable, str(script), str(root), signature],
        cwd=project_root(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def stop_child(process):
    if process.poll() is None:
        process.kill()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def child_result(process, timeout=60):
    out, err = process.communicate(timeout=timeout)
    if process.returncode != 0:
        raise AssertionError(f"child exited {process.returncode}: {err}")
    return json.loads(out.strip().splitlines()[-1])
