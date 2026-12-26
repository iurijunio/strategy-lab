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


FLIGHT_READY = "flight-ready"
FLIGHT_RELEASE = "flight-release"
FLIGHT_JOINING = "flight-joining"
CLOSING_BEFORE = "closing-before"
CLOSING_AFTER = "closing-after"
CLOSING_RELEASE = "closing-release"
LOCK_ATTEMPT = "lock-attempt"


def flight_paths(root):
    base = Path(root).parent
    return {
        "ready": base / FLIGHT_READY,
        "release": base / FLIGHT_RELEASE,
        "joining": base / FLIGHT_JOINING,
    }


def closing_paths(root):
    base = Path(root).parent
    return {
        "before": base / CLOSING_BEFORE,
        "after": base / CLOSING_AFTER,
        "release": base / CLOSING_RELEASE,
    }


def lock_attempt_path(root):
    return Path(root).parent / LOCK_ATTEMPT


def lock_holder_until(tmp_path, lock_path, marker, name="holder"):
    script = tmp_path / f"{name}_hold.py"
    script.write_text(
        "import sys, time\n"
        "from pathlib import Path\n"
        "from strategy_lab.platform.file_lock import file_lock\n"
        "lock = Path(sys.argv[1])\n"
        "ready = Path(sys.argv[2])\n"
        "marker = Path(sys.argv[3])\n"
        "with file_lock(lock, code='worker_running', hint='held'):\n"
        "    ready.write_text('ready', encoding='utf-8')\n"
        "    while not marker.exists():\n"
        "        time.sleep(0.005)\n",
        encoding="utf-8",
    )
    ready = tmp_path / f"{name}.ready"
    process = subprocess.Popen(
        [sys.executable, str(script), str(lock_path), str(ready), str(marker)],
        cwd=project_root(),
    )
    wait_for(ready.exists)
    return process


def child_script(
    *,
    delay=0.0,
    crash_before_record=False,
    interrupt=False,
    gate=False,
    closing_gate=None,
    lock_attempt_at=None,
    lock_wait_seconds=None,
):
    lines = [
        "import _thread, json, signal, sys, threading, time",
        "from pathlib import Path",
        "from strategy_lab.errors import SlabError",
        "from strategy_lab.jobs.worker.loop import run_worker",
        "from strategy_lab.storage.queue.rounds import list_rounds",
        "from strategy_lab.storage.queue.tasks import list_tasks",
        "signal.signal(signal.SIGINT, signal.default_int_handler)",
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
    if gate:
        lines += [
            "from strategy_lab.mining.search import search_round",
            "from strategy_lab.jobs.worker import loop as loop_module",
            f"flight_ready = root.parent / {FLIGHT_READY!r}",
            f"flight_release = root.parent / {FLIGHT_RELEASE!r}",
            f"flight_joining = root.parent / {FLIGHT_JOINING!r}",
            "original_evaluate = search_round.evaluate_test",
            "def blocked_evaluate(prepared, positions):",
            "    flight_ready.write_text('ready', encoding='utf-8')",
            "    while not flight_release.exists():",
            "        time.sleep(0.005)",
            "    return original_evaluate(prepared, positions)",
            "search_round.evaluate_test = blocked_evaluate",
            "original_join = loop_module._join_all",
            "def joining(threads, lock):",
            "    flight_joining.write_text('joining', encoding='utf-8')",
            "    return original_join(threads, lock)",
            "loop_module._join_all = joining",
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
            "def send_interrupt():",
            "    while not (root.parent / " + repr(FLIGHT_READY) + ").exists():",
            "        time.sleep(0.005)",
            "    _thread.interrupt_main()",
            "threading.Thread(target=send_interrupt, daemon=True).start()",
        ]
    if closing_gate:
        marker = CLOSING_BEFORE if closing_gate == "before" else CLOSING_AFTER
        lines += [
            "from contextlib import contextmanager",
            "from strategy_lab.jobs.worker import loop as loop_module",
            f"closing_marker = root.parent / {marker!r}",
            f"closing_release = root.parent / {CLOSING_RELEASE!r}",
            "original_session = loop_module.worker_session",
            "gate_state = {'used': False}",
            "@contextmanager",
            "def gated_session(data_path):",
            "    with original_session(data_path) as recovered:",
            "        yield recovered",
        ]
        if closing_gate == "before":
            lines += [
                "        if not gate_state['used']:",
                "            gate_state['used'] = True",
                "            closing_marker.write_text('closing', encoding='utf-8')",
                "            while not closing_release.exists():",
                "                time.sleep(0.005)",
            ]
        else:
            lines += [
                "    if not gate_state['used']:",
                "        gate_state['used'] = True",
                "        closing_marker.write_text('closing', encoding='utf-8')",
                "        while not closing_release.exists():",
                "            time.sleep(0.005)",
            ]
        lines += ["loop_module.worker_session = gated_session"]
    if lock_wait_seconds is not None:
        lines += [
            "from strategy_lab.jobs.state import worker_lock as worker_lock_module",
            f"worker_lock_module.WORKER_LOCK_WAIT_SECONDS = {lock_wait_seconds!r}",
        ]
    if lock_attempt_at:
        lines += [
            "from strategy_lab.platform import file_lock as file_lock_module",
            "original_acquire_once = file_lock_module._acquire_once",
            f"attempt_marker = root.parent / {LOCK_ATTEMPT!r}",
            "attempt_count = {'failed': 0}",
            "def counted_acquire(handle):",
            "    ok = original_acquire_once(handle)",
            "    if not ok:",
            "        attempt_count['failed'] += 1",
            f"        if attempt_count['failed'] == {lock_attempt_at!r}:",
            "            attempt_marker.write_text('attempt', encoding='utf-8')",
            "    return ok",
            "file_lock_module._acquire_once = counted_acquire",
        ]
    lines += [
        "try:",
        "    answer = run_worker(root, signature=signature)",
        "    print(json.dumps({'ok': True, 'answer': answer}), flush=True)",
        "except SlabError as exc:",
        "    print(json.dumps({'ok': False, 'code': exc.code, 'message': exc.message}), flush=True)",
    ]
    return "\n".join(lines) + "\n"


def wait_flight(process, path, timeout=180.0):
    target = Path(path)
    deadline = time.monotonic() + timeout
    while True:
        if target.exists():
            return
        code = process.poll()
        if code is not None:
            out, err = process.communicate(timeout=5)
            raise AssertionError(
                f"child exited {code} before {target.name}: {out} {err}"
            )
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"flight marker {target.name} was not reached in {timeout:g} seconds"
            )
        time.sleep(0.01)


def wait_process(process, predicate, timeout=180.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        code = process.poll()
        if code is not None:
            out, err = process.communicate(timeout=5)
            raise AssertionError(f"child exited {code} early: {out} {err}")
        time.sleep(interval)
    raise AssertionError("condition was not reached in time")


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
