import json
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from strategy_lab.config.paths import project_root
from strategy_lab.mining.search import search_round
from strategy_lab.mining.search.cells import CellLayout
from strategy_lab.mining.evaluation.evaluation import TestResult
from strategy_lab.mining.search.guided import build_guided
from strategy_lab.mining.evaluation.precompile import precompile_round
from strategy_lab.mining.search.round_result import (
    END_ONLY_REPEATS,
    END_STOPPED_BY_CALLER,
)
from trading_core.contracts.errors import ContractError
from trading_core.engine import fast_kernel, regions_kernel

from round_support import make_prepared, probe_signal, score_of, search_with


def make_fake(calls):
    def fake(prepared, positions):
        calls.append(positions)
        return TestResult(
            discarded=True,
            bound=0,
            score=score_of(positions),
            regions=None,
            trades=None,
            best=None,
        )

    return fake


class FakeArchive:
    def __len__(self):
        return 0


class FakeScheduler:
    def __init__(self, rows):
        self.rows = rows
        self.asked = 0
        self.told = []

    def ask(self):
        self.asked += 1
        return self.rows.copy()

    def tell(self, objective, measures):
        self.told.append((np.asarray(objective).copy(), np.asarray(measures).copy()))


def fake_guided(prepared, search):
    layout = CellLayout.for_round(
        prepared.round_item,
        search,
        tuple(param.name for param in prepared.strategy.params),
        main_parameters=(),
    )
    scheduler = FakeScheduler(
        np.zeros((int(search.batch_size), len(prepared.round_item.genes)))
    )
    return SimpleNamespace(scheduler=scheduler, archive=FakeArchive(), layout=layout)


def test_only_repeats_end_round(tmp_path, monkeypatch):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=10,
        max_tests_without_new=0,
        batch_size=2,
    )
    guided = fake_guided(prepared, search)
    calls = []
    monkeypatch.setattr(search_round, "build_guided", lambda *args, **kwargs: guided)
    monkeypatch.setattr(search_round, "evaluate_test", make_fake(calls))
    progress = []
    result = search_round.run_round(
        prepared,
        search,
        cores=1,
        on_batch=progress.append,
    )
    assert search_round.MAX_REPEAT_BATCHES == 10
    assert result.end_reason == END_ONLY_REPEATS
    assert result.tests == 1
    assert guided.scheduler.asked == 11
    assert len(guided.scheduler.told) == 11
    assert len(progress) == 11
    assert all(len(item[0]) == 2 for item in guided.scheduler.told)
    assert len(calls) == 1


def test_callback_stop_between_batches(tmp_path, monkeypatch):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=100,
        max_tests_without_new=0,
        batch_size=5,
    )
    calls = []
    monkeypatch.setattr(search_round, "evaluate_test", make_fake(calls))
    progress = []

    def on_batch(item):
        progress.append(item)
        return len(progress) == 2

    result = search_round.run_round(
        prepared,
        search,
        cores=1,
        on_batch=on_batch,
    )
    assert result.end_reason == END_STOPPED_BY_CALLER
    assert result.tests == 10
    assert result.batches == 2
    assert len(progress) == 2


def test_error_propagates_and_threads_stop(tmp_path, monkeypatch):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=100,
        max_tests_without_new=0,
        batch_size=8,
    )
    active = 0
    lock = threading.Lock()
    observed = []

    def failing(prepared_arg, positions):
        nonlocal active
        with lock:
            active += 1
            observed.append(positions)
        try:
            time.sleep(0.02)
            if len(observed) >= 2 and positions == observed[1]:
                raise RuntimeError("one test failed")
            return TestResult(
                discarded=True,
                bound=0,
                score=score_of(positions),
                regions=None,
                trades=None,
                best=None,
            )
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(search_round, "evaluate_test", failing)
    with pytest.raises(RuntimeError, match="one test failed"):
        search_round.run_round(prepared, search, cores=4)
    assert active == 0


def test_batch_size_from_config_drives_guided_emitters(tmp_path):
    prepared = make_prepared()
    for batch_size in (1, 5, 7, 216):
        search = search_with(
            tmp_path,
            max_tests_per_round=1,
            max_tests_without_new=0,
            batch_size=batch_size,
        )
        guided = build_guided(prepared, search)
        assert (
            sum(emitter.batch_size for emitter in guided.scheduler.emitters)
            == batch_size
        )
        solutions = guided.scheduler.ask()
        assert solutions.shape == (batch_size, len(prepared.round_item.genes))
        assert np.all((solutions >= 0.0) & (solutions <= 1.0))


def test_precompile_refuses_plain_python_signal():
    prepared = make_prepared(python_signal=True)
    with pytest.raises(ContractError) as info:
        precompile_round(prepared)
    assert info.value.reason == "not_numba"


def test_run_round_refuses_mismatched_good_region_min_trades(tmp_path, monkeypatch):
    prepared = make_prepared()
    search = search_with(
        tmp_path,
        max_tests_per_round=100,
        max_tests_without_new=0,
        batch_size=6,
        good_region_min_trades=400,
    )
    monkeypatch.setattr(search_round, "evaluate_test", make_fake([]))
    with pytest.raises(ValueError):
        search_round.run_round(prepared, search, cores=1)


PRECOMPILE_SCRIPT = r"""
import json
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests" / "mining"))

from round_support import make_prepared, probe_round, probe_signal, search_with
from strategy_lab.mining.evaluation.precompile import precompile_round
from strategy_lab.mining.search import search_round
from trading_core.engine import fast_kernel, regions_kernel

timeframe = sys.argv[1]
prepared = make_prepared(round_item=replace(probe_round(), timeframe=timeframe))

def counts():
    return (
        len(probe_signal.nopython_signatures),
        len(fast_kernel.run.nopython_signatures),
        len(regions_kernel.evaluate.nopython_signatures),
        len(regions_kernel.select.nopython_signatures),
    )

precompile_round(prepared)
before = counts()
with tempfile.TemporaryDirectory() as folder:
    search = search_with(
        Path(folder),
        max_tests_per_round=100,
        max_tests_without_new=0,
        batch_size=6,
    )
    result = search_round.run_round(prepared, search, cores=4)
after = counts()
print(json.dumps({"before": before, "after": after, "tests": result.tests}))
"""


@pytest.mark.parametrize("timeframe", ["M1", "M5"])
def test_precompile_populates_and_no_new_signatures_in_round(tmp_path, timeframe):
    script = tmp_path / "precompile_child.py"
    script.write_text(PRECOMPILE_SCRIPT, encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, str(script), timeframe],
        cwd=project_root(),
        capture_output=True,
        text=True,
        timeout=180,
        check=True,
    )
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    assert all(value > 0 for value in payload["before"])
    assert payload["tests"] == 24
    assert payload["after"] == payload["before"]
