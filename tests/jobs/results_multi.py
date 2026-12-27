import json
from types import SimpleNamespace

import duckdb

from job_support import make_project
from results_support import expected_lines, rewrite_parquet, run_small_search
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.storage.queue.rounds import list_rounds
from strategy_lab.storage.queue.tasks import get_task

PARAM_VALUES = {
    "channel_period": [1, 2, 3],
    "offset_ticks": [0, 1],
    "min_width_points": [10, 20, 30],
}
VARY_QUERY = (
    "SELECT * EXCLUDE (file_row_number) REPLACE ("
    "CAST((file_row_number % 3) AS SMALLINT) AS position_channel_period, "
    "CAST((file_row_number % 2) AS SMALLINT) AS position_offset_ticks, "
    "CAST(((file_row_number + 1) % 3) AS SMALLINT) AS position_min_width_points"
    ") FROM read_parquet(?, file_row_number=true)"
)
SCAN_QUERY = (
    "SELECT * REPLACE ("
    "CAST(line_index % 2 = 0 AS BOOLEAN) AS to_scan, "
    "CASE WHEN line_index % 2 = 0 THEN NULL "
    "ELSE 'best_fr_below_seed_min' END AS reason"
    ") FROM read_parquet(?)"
)


def read_metadata(path):
    with duckdb.connect(":memory:") as connection:
        rows = connection.execute(
            "SELECT key, value FROM parquet_kv_metadata(?)", [str(path)]
        ).fetchall()
    return {
        key.decode("utf-8") if isinstance(key, bytes) else str(key): (
            value.decode("utf-8") if isinstance(value, bytes) else str(value)
        )
        for key, value in rows
    }


def vary_parameters(regions_path):
    metadata = read_metadata(regions_path)
    genes = json.loads(metadata["slab_round_genes"])
    for gene in genes:
        if gene["name"] in PARAM_VALUES:
            gene["values"] = PARAM_VALUES[gene["name"]]
    rewrite_parquet(
        regions_path,
        VARY_QUERY,
        [str(regions_path)],
        metadata_override={
            "slab_round_genes": json.dumps(genes, separators=(",", ":"))
        },
    )


def build_multi_project(base):
    project = make_project(
        base,
        name="multi",
        sheet={"timeframes": ["M5", "M15"]},
        search={"directions": ["long", "both"], "stop_types": ["points", "percent"]},
        strategy={"exit_modes": ["no_signal_exit"]},
    )
    task = run_small_search(project)
    folder = project.data_path / get_task(project.data_path, task.id).result_folder
    for row in list_rounds(project.data_path, task.id):
        regions_path, lines_path = round_paths(folder, row.round_key)
        vary_parameters(regions_path)
        rewrite_parquet(lines_path, SCAN_QUERY, [str(lines_path)])
    return SimpleNamespace(
        root=project.root,
        data_path=project.data_path,
        task_id=task.id,
        lines=expected_lines(project, task.id),
    )
