import shutil
from types import SimpleNamespace

import pytest
from results_reference import query_items, reference_page
from results_support import expected_lines, rewrite_parquet

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.results import search_lines
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task


def copied_project(multi_results, tmp_path, name="copy"):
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


def round_files(project, round_number):
    row = next(
        row
        for row in list_rounds(project.data_path, project.task_id)
        if row.round_number == round_number
    )
    folder = (
        project.data_path / get_task(project.data_path, project.task_id).result_folder
    )
    regions_path, lines_path = round_paths(folder, row.round_key)
    return row, regions_path, lines_path


def test_damaged_round_does_not_block_filtered_round(multi_results, tmp_path):
    project = copied_project(multi_results, tmp_path)
    row, regions_path, _ = round_files(project, 2)
    regions_path.write_bytes(b"not a parquet file")
    payload = search_lines(
        project.root,
        project.task_id,
        params=query_items(round="1", page_size="200"),
    )
    expected, total, pages = reference_page(
        project.lines,
        {"round_number": 1},
        page=1,
        page_size=200,
    )
    assert payload["total_lines"] == total
    assert payload["total_pages"] == pages
    assert payload["lines"] == expected
    with pytest.raises(SlabError) as info:
        search_lines(project.root, project.task_id)
    assert info.value.code == "round_file_corrupted"
    assert info.value.details["round"] == row.round_number
    assert row.round_key in info.value.message


def test_round_filter_then_all_rounds_covers_every_line_once(multi_results, tmp_path):
    project = copied_project(multi_results, tmp_path)
    filtered = search_lines(
        project.root,
        project.task_id,
        params=query_items(round="3", page_size="200"),
    )
    expected_filtered, _, _ = reference_page(
        project.lines,
        {"round_number": 3},
        page=1,
        page_size=200,
    )
    assert filtered["lines"] == expected_filtered
    ordered, total, pages = reference_page(project.lines, {}, page=1, page_size=1000)
    collected = []
    for page in range(1, (total + 136) // 137 + 1):
        payload = search_lines(
            project.root,
            project.task_id,
            params=query_items(page=str(page), page_size="137"),
        )
        start = (page - 1) * 137
        assert payload["lines"] == ordered[start : start + 137]
        assert payload["total_lines"] == total
        assert payload["total_pages"] == (total + 136) // 137
        collected.extend(payload["lines"])
    assert [line["id"] for line in collected] == [line["id"] for line in ordered]
    assert len(set(line["id"] for line in collected)) == total


def test_cached_round_changed_while_another_queried_reloads_when_needed(
    multi_results, tmp_path
):
    project = copied_project(multi_results, tmp_path)
    search_lines(
        project.root,
        project.task_id,
        params=query_items(round="1", page_size="200"),
    )
    _, _, lines_path = round_files(project, 1)
    rewrite_parquet(
        lines_path,
        "SELECT * REPLACE (CAST(999999.0 AS DOUBLE) AS median_fr) FROM read_parquet(?)",
        [str(lines_path)],
    )
    second = search_lines(
        project.root,
        project.task_id,
        params=query_items(round="2", page_size="200"),
    )
    expected_second, _, _ = reference_page(
        project.lines,
        {"round_number": 2},
        page=1,
        page_size=200,
    )
    assert second["lines"] == expected_second
    fresh = expected_lines(project, project.task_id)
    expected_first, _, _ = reference_page(
        fresh,
        {"round_number": 1},
        page=1,
        page_size=200,
    )
    first = search_lines(
        project.root,
        project.task_id,
        params=query_items(round="1", page_size="200"),
    )
    assert first["lines"] == expected_first
    assert first["lines"][0]["median_fr"] == 999999.0


def test_filtered_round_does_not_recheck_other_cached_rounds(multi_results, tmp_path):
    project = copied_project(multi_results, tmp_path)
    search_lines(
        project.root,
        project.task_id,
        params=query_items(round="1", page_size="200"),
    )
    row, regions_path, _ = round_files(project, 1)
    regions_path.write_bytes(b"not a parquet file")
    second = search_lines(
        project.root,
        project.task_id,
        params=query_items(round="2", page_size="200"),
    )
    expected, _, _ = reference_page(
        project.lines,
        {"round_number": 2},
        page=1,
        page_size=200,
    )
    assert second["lines"] == expected
    with pytest.raises(SlabError) as info:
        search_lines(
            project.root,
            project.task_id,
            params=query_items(round="1", page_size="200"),
        )
    assert info.value.code == "round_file_corrupted"
    assert info.value.details["round"] == row.round_number
