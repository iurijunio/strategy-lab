import threading

from family_support import make_task_project_for_hand

from strategy_lab.mining.families import trades as trades_module
from strategy_lab.mining.families.trades import recompute_lines
from strategy_lab.mining.files.line_reader import read_round_lines
from strategy_lab.storage.candles.pins import read_task_candles


def test_recompute_lines_reuses_market_for_same_days_and_close(tmp_path, monkeypatch):
    root, data_path, task, folder, round_item, job = make_task_project_for_hand(
        tmp_path, monkeypatch
    )
    lines = read_round_lines(folder, 1, round_item.key, marked_only=True)
    assert len(lines) == 1
    line = lines[0]
    duplicated = {**line, "id": "1-1"}
    calls = []
    original = trades_module.fast.market_from_arrays

    def counted(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(trades_module.fast, "market_from_arrays", counted)
    pinned = read_task_candles(data_path, task.id)
    one = recompute_lines(
        [line, duplicated],
        job.strategy,
        job.sheet,
        pinned.candles,
        "M1",
        1,
    )
    assert set(one) == {"1-0", "1-1"}
    assert len(calls) == 1
    calls.clear()
    four = recompute_lines(
        [line, duplicated],
        job.strategy,
        job.sheet,
        pinned.candles,
        "M1",
        4,
    )
    assert set(four) == set(one)
    assert all(list(four[key]) == list(one[key]) for key in one)
    assert len(calls) == 1


def test_market_cache_is_bounded_and_thread_safe():
    cache = trades_module._MarketCache(2)
    builds = []
    lock = threading.Lock()

    def build(key):
        with lock:
            builds.append(key)
        return {"key": key}

    for key in (1, 2, 3, 1):
        cache.get_or_build(key, lambda key=key: build(key))
    assert len(cache) <= 2
    assert builds == [1, 2, 3, 1]
    errors = []

    def worker(offset):
        try:
            for value in range(40):
                key = (value + offset) % 7
                item = cache.get_or_build(key, lambda key=key: build(key))
                assert item["key"] == key
                assert len(cache) <= 2
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert not errors, errors
    assert all(not thread.is_alive() for thread in threads)
