import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TWO_ROUNDS = {"exit_modes": ["no_signal_exit", "opposite_signal"]}

CHILD = r"""
import os, sys, time
from pathlib import Path
delay = float(os.environ.get("SLAB_TEST_DELAY", "0"))
if delay:
    from strategy_lab.mining.search import search_round
    original = search_round.evaluate_test
    def slow(prepared, positions):
        time.sleep(delay)
        return original(prepared, positions)
    search_round.evaluate_test = slow
from strategy_lab.cli.main import main
raise SystemExit(main(sys.argv[2:], Path(sys.argv[1])))
"""


def run_cli(root, *args, timeout=120, delay=None):
    env = os.environ.copy()
    if delay is not None:
        env["SLAB_TEST_DELAY"] = str(delay)
    result = subprocess.run(
        [sys.executable, "-c", CHILD, str(root), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    return result.returncode, result.stdout, result.stderr


def cli_ok(root, *args, timeout=120, delay=None):
    code, out, err = run_cli(root, *args, timeout=timeout, delay=delay)
    assert code == 0, (args, code, out, err)
    return json.loads(out)


def start_worker(root, delay):
    env = os.environ.copy()
    env["SLAB_TEST_DELAY"] = str(delay)
    return subprocess.Popen(
        [sys.executable, "-c", CHILD, str(root), "worker"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def stop_process(process):
    if process.poll() is None:
        process.kill()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        pass


def wait_for(predicate, timeout=90.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("condition was not reached in time")
