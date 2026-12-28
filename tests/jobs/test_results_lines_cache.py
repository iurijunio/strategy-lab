from concurrent.futures import ThreadPoolExecutor
import json
import shutil
from types import SimpleNamespace

import pytest
from results_multi import read_metadata
from results_reference import query_items, reference_page
from results_support import expected_lines, rewrite_parquet

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.results import search_lines
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task


def copied_project(multi_results, tmp_path):
    root = tmp_path / "copy"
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


def round_files(project, round_number=1):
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


def test_cached_result_is_refreshed_when_round_file_changes(multi_results, tmp_path):
    project = copied_project(multi_results, tmp_path)
    warm = search_lines(
        project.root,
        project.task_id,
        params=query_items(page="1", page_size="200"),
    )
    assert warm["total_lines"] == len(project.lines)
    row, _, lines_path = round_files(project, 1)
    rewrite_parquet(
        lines_path,
        "SELECT * REPLACE (CAST(999999.0 AS DOUBLE) AS median_fr) FROM read_parquet(?)",
        [str(lines_path)],
    )
    fresh = expected_lines(project, project.task_id)
    assert fresh != project.lines
    payload = search_lines(
        project.root,
        project.task_id,
        params=query_items(page="1", page_size="200"),
    )
    expected, total, _ = reference_page(fresh, {}, page=1, page_size=200)
    assert total == len(fresh)
    assert payload["total_lines"] == total
    assert payload["lines"] == expected
    assert payload["lines"][0]["round"] == row.round_number
    assert payload["lines"][0]["median_fr"] == 999999.0


def test_cached_result_refuses_damaged_and_missing_replaced_files(
    multi_results, tmp_path
):
    project = copied_project(multi_results, tmp_path)
    search_lines(project.root, project.task_id)
    row, regions_path, lines_path = round_files(project, 2)
    original = regions_path.read_bytes()
    regions_path.write_bytes(b"not a parquet file")
    with pytest.raises(SlabError) as damaged:
        search_lines(project.root, project.task_id)
    assert damaged.value.code == "round_file_corrupted"
    assert damaged.value.details["round"] == row.round_number
    assert row.round_key in damaged.value.message
    regions_path.write_bytes(original)
    restored = search_lines(project.root, project.task_id)
    assert restored["total_lines"] == len(project.lines)
    lines_path.unlink()
    with pytest.raises(SlabError) as gone:
        search_lines(project.root, project.task_id)
    assert gone.value.code == "round_file_not_found"
    assert gone.value.details["round"] == row.round_number
    assert row.round_key in gone.value.message


def test_cached_results_are_safe_across_threads(multi_results, tmp_path):
    project = copied_project(multi_results, tmp_path)
    requests = [
        (
            {"timeframe": "M15"},
            {"timeframes": ["M15"]},
            "median_fr",
            "desc",
            1,
            50,
        ),
        (
            {"direction": "both", "sweep": "true"},
            {"direction": "both", "sweep": True},
            "net",
            "asc",
            1,
            20,
        ),
        ({"weekdays": "tue,wed"}, {"weekdays": ["tue", "wed"]}, "stop", "desc", 2, 10),
        ({}, {}, "parameters.channel_period", "asc", 1, 200),
        (
            {"min_fr": "300", "min_trades": "4"},
            {"min_fr": 300.0, "min_trades": 4},
            "trades",
            "desc",
            1,
            30,
        ),
        ({"round": "3"}, {"round_number": 3}, "weekdays", "asc", 1, 20),
    ]
    expanded = [requests[index % len(requests)] for index in range(18)]

    def run_one(item):
        query, options, sort, order, page, page_size = item
        params = query_items(
            sort=sort,
            order=order,
            page=str(page),
            page_size=str(page_size),
            **query,
        )
        payload = search_lines(project.root, project.task_id, params=params)
        expected, total, pages = reference_page(
            project.lines,
            options,
            sort=sort,
            order=order,
            page=page,
            page_size=page_size,
        )
        return payload, expected, total, pages

    with ThreadPoolExecutor(max_workers=6) as pool:
        answers = list(pool.map(run_one, expanded))
    for payload, expected, total, pages in answers:
        assert payload["lines"] == expected
        assert payload["total_lines"] == total
        assert payload["total_pages"] == pages


def test_null_parameter_sorts_last_in_both_orders(multi_results, tmp_path):
    project = copied_project(multi_results, tmp_path)
    row, regions_path, _ = round_files(project, 1)
    metadata = read_metadata(regions_path)
    genes = [
        gene
        for gene in json.loads(metadata["slab_round_genes"])
        if gene["name"] != "offset_ticks"
    ]
    rewrite_parquet(
        regions_path,
        "SELECT * EXCLUDE (position_offset_ticks) FROM read_parquet(?)",
        [str(regions_path)],
        metadata_override={
            "slab_round_genes": json.dumps(genes, separators=(",", ":"))
        },
    )
    fresh = expected_lines(project, project.task_id)
    missing = [
        line
        for line in fresh
        if line["round"] == row.round_number
        and "offset_ticks" not in line["parameters"]
    ]
    assert missing
    for order in ("asc", "desc"):
        expected, total, _ = reference_page(
            fresh,
            {},
            sort="parameters.offset_ticks",
            order=order,
            page=1,
            page_size=1000,
        )
        pages = (total + 199) // 200
        collected = []
        for page in range(1, pages + 1):
            payload = search_lines(
                project.root,
                project.task_id,
                params=query_items(
                    sort="parameters.offset_ticks",
                    order=order,
                    page=str(page),
                    page_size="200",
                ),
            )
            start = (page - 1) * 200
            assert payload["lines"] == expected[start : start + 200]
            assert payload["total_pages"] == pages
            collected.extend(payload["lines"])
        assert collected[-len(missing) :] == missing
        assert all(
            "offset_ticks" not in line["parameters"]
            for line in collected[-len(missing) :]
        )
