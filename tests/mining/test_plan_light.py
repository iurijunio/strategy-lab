import json
import shutil
import subprocess
import sys
from pathlib import Path

from strategy_lab.config.paths import project_root

CHILD = r"""
import json, sys
from pathlib import Path

root = Path(sys.argv[1])
from strategy_lab import strategies as registry
from strategy_lab.config.load import load_config
from strategy_lab.jobs.manage.start import start_search
from strategy_lab.mining.planning.plan import plan_payload, search_plan

plan = search_plan(root, "channel_breakout", "win")
payload = plan_payload(plan)
changes = {"search": {"directions": ["long", "short"]}}
changed = plan_payload(search_plan(root, "channel_breakout", "win", changes))
started = start_search(
    root,
    "channel_breakout",
    "win",
    changes,
    run_requested=True,
)
names = [
    "device",
    "import",
    "search",
    "instruments/win",
    "strategies/channel_breakout",
]
loaded = {name: load_config(root, name).model is not None for name in names}
declarations = [item.name for item in registry.list_declarations()]
bad = sorted(
    name for name in ("numba", "llvmlite", "ribs") if name in sys.modules
)
print(
    "LIGHT:"
    + json.dumps(
        {
            "rounds": payload["total_rounds"],
            "changed_rounds": changed["total_rounds"],
            "started_rounds": started["total_rounds"],
            "loaded": loaded,
            "declarations": declarations,
            "bad": bad,
        }
    )
)
"""


def test_plan_config_and_declarations_do_not_import_numba_or_ribs(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(
        project_root() / "configs" / "defaults",
        root / "configs" / "defaults",
    )
    result = subprocess.run(
        [sys.executable, "-c", CHILD, str(root)],
        cwd=project_root(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    marker = [line for line in result.stdout.splitlines() if line.startswith("LIGHT:")]
    assert marker, result.stdout
    answer = json.loads(marker[-1][len("LIGHT:") :])
    assert answer["rounds"] == 182
    assert answer["changed_rounds"] == answer["started_rounds"]
    assert answer["started_rounds"] < answer["rounds"]
    assert all(answer["loaded"].values())
    assert answer["declarations"] == ["channel_breakout"]
    assert answer["bad"] == []
