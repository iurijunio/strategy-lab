from concurrent.futures import ThreadPoolExecutor

import pytest
from round_support import make_prepared, search_with

from strategy_lab.mining.evaluation.evaluation import TestResult
from strategy_lab.mining.evaluation.signal_cache import SignalCache
from strategy_lab.mining.files.round_store import run_and_store_round
from strategy_lab.mining.search import search_round


def fake_result(prepared, positions):
    return TestResult(
        discarded=True,
        bound=0,
        score=0.0,
        regions=None,
        trades=None,
        best=None,
    )


def failing_result(prepared, positions):
    raise ValueError("boom in round")


def test_run_round_uses_external_pool_and_does_not_shut_it_down(monkeypatch, tmp_path):
    monkeypatch.setattr(search_round, "evaluate_test", fake_result)
    prepared = make_prepared()
    search = search_with(tmp_path, max_tests_per_round=2, batch_size=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        search_round.run_round(prepared, search, pool=pool)
        assert pool.submit(lambda: 7).result(timeout=10) == 7


def test_run_round_keeps_external_pool_alive_after_error(monkeypatch, tmp_path):
    monkeypatch.setattr(search_round, "evaluate_test", failing_result)
    prepared = make_prepared()
    search = search_with(tmp_path, max_tests_per_round=2, batch_size=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        with pytest.raises(ValueError, match="boom in round"):
            search_round.run_round(prepared, search, pool=pool)
        assert pool.submit(lambda: 11).result(timeout=10) == 11


def test_run_and_store_round_accepts_external_pool(monkeypatch, tmp_path):
    monkeypatch.setattr(search_round, "evaluate_test", fake_result)
    prepared = make_prepared()
    search = search_with(tmp_path, max_tests_per_round=2, batch_size=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        run_and_store_round(tmp_path / "round", prepared, search, pool=pool)
        assert pool.submit(lambda: 13).result(timeout=10) == 13


def seed_cache(cache):
    import numpy as np

    from trading_core.engine.fast import SignalSet

    value = SignalSet(
        entry_long=np.zeros(10, dtype=np.int32),
        entry_short=np.zeros(10, dtype=np.int32),
    )
    cache.put(("seed",), value)
    assert len(cache) == 1
    assert cache.size_bytes > 0


def test_run_and_store_clears_cache_after_error(monkeypatch, tmp_path):
    monkeypatch.setattr(search_round, "evaluate_test", failing_result)
    cache = SignalCache.from_megabytes(1)
    seed_cache(cache)
    prepared = make_prepared(cache=cache)
    search = search_with(tmp_path, max_tests_per_round=2, batch_size=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        with pytest.raises(ValueError, match="boom in round"):
            run_and_store_round(tmp_path / "round", prepared, search, pool=pool)
        assert len(cache) == 0
        assert cache.size_bytes == 0


def test_run_and_store_clears_cache_after_caller_stop(monkeypatch, tmp_path):
    monkeypatch.setattr(search_round, "evaluate_test", fake_result)
    cache = SignalCache.from_megabytes(1)
    seed_cache(cache)
    prepared = make_prepared(cache=cache)
    search = search_with(tmp_path, max_tests_per_round=2, batch_size=1)
    summary = run_and_store_round(
        tmp_path / "round",
        prepared,
        search,
        cores=1,
        on_batch=lambda progress: True,
    )
    assert summary.end_reason == "stopped_by_caller"
    assert len(cache) == 0
    assert cache.size_bytes == 0


def test_run_and_store_clears_cache_after_before_commit_cancel(monkeypatch, tmp_path):
    monkeypatch.setattr(search_round, "evaluate_test", fake_result)
    cache = SignalCache.from_megabytes(1)
    seed_cache(cache)
    prepared = make_prepared(cache=cache)
    search = search_with(tmp_path, max_tests_per_round=2, batch_size=1)
    result = run_and_store_round(
        tmp_path / "round",
        prepared,
        search,
        cores=1,
        before_commit=lambda summary: False,
    )
    assert result is None
    assert len(cache) == 0
    assert cache.size_bytes == 0
