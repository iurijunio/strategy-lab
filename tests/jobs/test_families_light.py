import json
import subprocess
import sys
from pathlib import Path

from job_support import INSTRUMENT, STRATEGY_NAME, make_project

from strategy_lab.config.load import load_config
from strategy_lab.jobs.prepare.configuration import configuration_snapshot
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import change_state, create_task

ROOT = Path(__file__).resolve().parents[2]
ROUND_KEY = "M1:long:points:stop_multiple:no_signal_exit"


def test_shared_family_functions_load_no_numba_ribs_or_cli(tmp_path):
    project = make_project(tmp_path)
    snapshot = configuration_snapshot(
        load_config(project.root, f"strategies/{STRATEGY_NAME}").model,
        load_config(project.root, "search").model,
        load_config(project.root, f"instruments/{INSTRUMENT}").model,
    )
    task = create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        configuration=snapshot,
        total_rounds=1,
    )
    start_round(project.data_path, task.id, 1, ROUND_KEY)
    summary = {
        "round_key": ROUND_KEY,
        "end_reason": "limit",
        "tests": 1,
        "discarded_tests": 0,
        "tests_with_good_region": 0,
        "good_region_count": 0,
        "stored_region_count": 0,
        "lines": 0,
        "lines_to_scan": 0,
        "elapsed_seconds": 0.0,
        "last_find_test": None,
        "regions_evaluated": 0,
        "tests_without_acceptable_region": 1,
        "sharpe_count": 0,
        "sharpe_mean": None,
        "sharpe_variance": None,
        "sharpe_best": None,
        "find_count": 0,
    }
    record_round_result(
        project.data_path,
        task.id,
        1,
        summary,
        attempt_date="2026-01-10",
    )
    assert change_state(project.data_path, task.id, "queued", "running")
    assert change_state(project.data_path, task.id, "running", "done")
    script = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from strategy_lab.jobs.manage.families import family_items, redo_families\n"
        "from strategy_lab.storage.queue.tasks import get_task\n"
        "root = Path(sys.argv[1])\n"
        "task_id = int(sys.argv[2])\n"
        "before = family_items(root / 'data', get_task(root / 'data', task_id))\n"
        "after = redo_families(root, task_id)\n"
        "bad = sorted(\n"
        "    name for name in list(sys.modules)\n"
        "    if name in {'numba', 'llvmlite', 'ribs'}\n"
        "    or name.startswith(('numba.', 'llvmlite.', 'ribs.', 'strategy_lab.cli'))\n"
        ")\n"
        "print(json.dumps({\n"
        "    'bad': bad,\n"
        "    'before': [item['state'] for item in before],\n"
        "    'after': [item['state'] for item in after['families']],\n"
        "}))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script, str(project.root), str(task.id)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {"bad": [], "before": ["missing"], "after": ["queued"]}
