import subprocess
import sys
import time
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil
import pytest

from strategy_lab.platform import usage

CHILD = """
import sys
data = bytearray(200 * 1024 * 1024)
for index in range(0, len(data), 4096):
    data[index] = 1
print("ready", flush=True)
while True:
    pass
"""


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ([sys.executable, "-c", "pass"], True),
        ([str(Path(sys.prefix) / "Scripts" / "slab.exe"), "tui"], True),
        (["python", "-m", "strategy_lab.jobs.worker"], True),
        ([str(Path(sys.prefix).parent / "other" / "python.exe")], False),
        ([sys.prefix + "-other/python.exe"], False),
        (["python", "strategy_lab_notes.py"], False),
        ([""], False),
        ([], False),
    ],
)
def test_project_commands(command, expected):
    assert usage.is_project_command(command) is expected


def read_in_new_thread(meter):
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(meter.read).result()


def test_child_of_the_project_counts_in_memory_and_cpu(monkeypatch):
    monkeypatch.setattr(usage, "MIN_INTERVAL_SECONDS", 0.0)
    meter = usage.UsageMeter()
    first = meter.read()
    assert first["project"]["cpu_percent"] is None
    assert first["device"]["cpu_percent"] is None
    child = subprocess.Popen([sys.executable, "-c", CHILD], stdout=subprocess.PIPE)
    try:
        assert child.stdout.readline().strip() == b"ready"
        read_in_new_thread(meter)
        time.sleep(1.0)
        second = read_in_new_thread(meter)
    finally:
        for process in psutil.Process(child.pid).children(recursive=True):
            process.kill()
        child.kill()
        child.communicate()
    grown = second["project"]["memory_mb"] - first["project"]["memory_mb"]
    assert grown >= 150
    one_core = 100.0 / psutil.cpu_count()
    assert one_core * 0.5 <= second["project"]["cpu_percent"] <= 100.0
    assert one_core * 0.5 <= second["device"]["cpu_percent"] <= 100.0
    device = second["device"]
    assert 0 < device["memory_mb"] <= device["total_memory_mb"]


def test_readings_close_together_repeat_the_last_answer():
    meter = usage.UsageMeter()
    assert meter.read() is meter.read()


@pytest.mark.parametrize(
    ("fields", "first", "second"),
    [
        ("user system idle", (10, 10, 80), (40, 20, 140)),
        ("user idle iowait guest", (10, 80, 5, 4), (50, 130, 15, 24)),
    ],
)
def test_device_cpu_is_the_busy_share_between_readings(
    monkeypatch, fields, first, second
):
    times = namedtuple("times", fields)
    answers = iter([times(*first), times(*second)])
    monkeypatch.setattr(usage, "MIN_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(usage.psutil, "cpu_times", lambda: next(answers))
    meter = usage.UsageMeter()
    meter.read()
    assert meter.read()["device"]["cpu_percent"] == 40.0


def denied(*_):
    raise PermissionError("denied")


@pytest.mark.parametrize("name", ["virtual_memory", "process_iter", "cpu_count"])
def test_what_the_system_denies_is_null(monkeypatch, name):
    monkeypatch.setattr(usage, "MIN_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(usage.psutil, name, denied)
    meter = usage.UsageMeter()
    meter.read()
    time.sleep(0.05)
    answer = meter.read()
    if name == "virtual_memory":
        assert answer["device"]["memory_mb"] is None
        assert answer["device"]["total_memory_mb"] is None
        assert answer["project"]["memory_mb"] > 0
    else:
        assert answer["project"] == {"memory_mb": None, "cpu_percent": None}
        assert answer["device"]["memory_mb"] > 0


def test_device_that_hides_its_cpu_gives_null(monkeypatch):
    monkeypatch.setattr(usage, "MIN_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(usage.psutil, "cpu_times", denied)
    meter = usage.UsageMeter()
    meter.read()
    time.sleep(0.05)
    answer = meter.read()
    assert answer["device"]["cpu_percent"] is None
    assert answer["project"]["cpu_percent"] is not None


def test_device_with_frozen_counters_gives_null(monkeypatch):
    frozen = psutil.cpu_times()
    monkeypatch.setattr(usage, "MIN_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(usage.psutil, "cpu_times", lambda: frozen)
    meter = usage.UsageMeter()
    meter.read()
    assert meter.read()["device"]["cpu_percent"] is None
