import subprocess
import sys
import time
from pathlib import Path

import pytest

from strategy_lab.errors import SlabError

ROOT = Path(__file__).resolve().parents[2]


def subprocess_lock(tmp_path, lock_path):
    script = tmp_path / "hold_lock.py"
    script.write_text(
        "import json, sys, time\n"
        "from pathlib import Path\n"
        "from strategy_lab.platform.file_lock import file_lock\n"
        "lock = Path(sys.argv[1])\n"
        "ready = Path(sys.argv[2])\n"
        "with file_lock(lock, code='worker_running', hint='held'):\n"
        "    ready.write_text('ready')\n"
        "    time.sleep(30)\n",
        encoding="utf-8",
    )
    ready = tmp_path / "lock.ready"
    process = subprocess.Popen(
        [sys.executable, str(script), str(lock_path), str(ready)],
        cwd=ROOT,
    )
    deadline = time.monotonic() + 20
    while not ready.exists():
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return process


def error_code(func, *args, **kwargs):
    with pytest.raises(SlabError) as info:
        func(*args, **kwargs)
    return info.value


def sample_summary(round_key, tests=6, find_count=2):
    return {
        "round_key": round_key,
        "end_reason": "limit",
        "tests": tests,
        "discarded_tests": 0,
        "tests_with_good_region": 1,
        "good_region_count": 1,
        "stored_region_count": 1,
        "lines": 1,
        "lines_to_scan": 0,
        "elapsed_seconds": 1.5,
        "last_find_test": 3,
        "find_count": find_count,
        "regions_evaluated": 30,
        "tests_without_acceptable_region": 1,
        "sharpe_count": 5,
        "sharpe_mean": 0.5,
        "sharpe_variance": 0.25,
        "sharpe_best": 1.5,
    }
