from collections import OrderedDict
import shutil
from types import SimpleNamespace

import psutil
from results_reference import query_items, reference_page
from results_support import expected_lines

from strategy_lab.jobs.manage.results import search_lines
from strategy_lab.mining.files import results_cache
from strategy_lab.storage.database import open_database, write_transaction


def copied_project(multi_results, tmp_path, name):
    root = tmp_path / name
    shutil.copytree(multi_results.root, root)
    data_path = root / "data"
    project = SimpleNamespace(root=root, data_path=data_path)
    lines = expected_lines(project, multi_results.task_id)
    return SimpleNamespace(
        root=root,
        data_path=data_path,
        task_id=multi_results.task_id,
        lines=lines,
    )


def test_cache_evicts_entries_over_line_limit(multi_results, tmp_path, monkeypatch):
    monkeypatch.setattr(results_cache, "_ENTRIES", OrderedDict())
    monkeypatch.setattr(results_cache, "MAX_CACHED_SEARCHES", 4)
    monkeypatch.setattr(results_cache, "MAX_CACHED_LINES", len(multi_results.lines))
    first = copied_project(multi_results, tmp_path, "first")
    second = copied_project(multi_results, tmp_path, "second")
    try:
        answer = search_lines(
            first.root,
            first.task_id,
            params=query_items(page="1", page_size="200"),
        )
        assert answer["total_lines"] == len(first.lines)
        assert len(results_cache._ENTRIES) == 1
        answer = search_lines(
            second.root,
            second.task_id,
            params=query_items(page="1", page_size="200"),
        )
        assert answer["total_lines"] == len(second.lines)
        assert len(results_cache._ENTRIES) == 1
        answer = search_lines(
            first.root,
            first.task_id,
            params=query_items(page="1", page_size="200"),
        )
        assert answer["total_lines"] == len(first.lines)
        assert len(results_cache._ENTRIES) == 1
    finally:
        for key in list(results_cache._ENTRIES):
            results_cache._drop_locked(key)


def test_cached_search_keeps_few_threads(multi_results, monkeypatch):
    monkeypatch.setattr(results_cache, "_ENTRIES", OrderedDict())
    process = psutil.Process()
    before = process.num_threads()
    try:
        search_lines(
            multi_results.root,
            multi_results.task_id,
            params=query_items(page="1", page_size="20"),
        )
        assert len(results_cache._ENTRIES) == 1
        assert process.num_threads() - before <= 4
    finally:
        for key in list(results_cache._ENTRIES):
            results_cache._drop_locked(key)


def test_round_removed_from_search_is_removed_from_cache(multi_results, tmp_path):
    project = copied_project(multi_results, tmp_path, "removed")
    before = search_lines(
        project.root,
        project.task_id,
        params=query_items(page="1", page_size="200"),
    )
    assert before["total_lines"] == len(project.lines)
    with open_database(project.data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                "DELETE FROM rounds WHERE task_id = ? AND round_number = ?",
                (project.task_id, 1),
            )
    fresh = expected_lines(project, project.task_id)
    assert len(fresh) < len(project.lines)
    payload = search_lines(
        project.root,
        project.task_id,
        params=query_items(page="1", page_size="200"),
    )
    expected, total, pages = reference_page(fresh, {}, page=1, page_size=200)
    assert payload["total_lines"] == total
    assert payload["total_pages"] == pages
    assert payload["lines"] == expected
    assert all(line["round"] != 1 for line in payload["lines"])
