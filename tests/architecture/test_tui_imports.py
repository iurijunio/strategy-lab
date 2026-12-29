import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from api_cli_imports_check import import_targets, module_name, violates_package

ROOT = Path(__file__).resolve().parents[2]
PROJECT_PACKAGES = ("strategy_lab", "trading_core")
ALLOWED = (
    "strategy_lab.tui",
    "strategy_lab.config",
    "strategy_lab.platform",
    "strategy_lab.errors",
)
LOADED_CHILD = r"""
import importlib
import json
import sys

importlib.import_module(sys.argv[1])
refused = sys.argv[2].split(",")
bad = sorted(
    name
    for name in sys.modules
    if any(name == item or name.startswith(item + ".") for item in refused)
)
print("LOADED:" + json.dumps(bad))
"""


def find_violations(src):
    base = src / "strategy_lab"
    paths = sorted((base / "tui").rglob("*.py"))
    if not paths:
        return ["tui folder not found"]
    violations = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for target in import_targets(tree, module_name(base, path), path):
            if target == "strategy_lab":
                continue
            if not any(violates_package(target, item) for item in PROJECT_PACKAGES):
                continue
            if not any(violates_package(target, item) for item in ALLOWED):
                violations.append(f"{path.relative_to(src).as_posix()}: {target}")
    return violations


def loaded_modules(module, refused):
    result = subprocess.run(
        [sys.executable, "-c", LOADED_CHILD, module, ",".join(refused)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    marker = [line for line in result.stdout.splitlines() if line.startswith("LOADED:")]
    return json.loads(marker[-1][len("LOADED:") :])


def test_tui_imports_only_allowed_packages():
    assert find_violations(ROOT / "src") == []


@pytest.mark.parametrize(
    "text",
    [
        "from strategy_lab.api.app import create_app\n",
        "from strategy_lab import jobs\n",
        "from ..storage import database\n",
        "def late():\n    import strategy_lab.mining.files\n",
        "import trading_core\n",
    ],
)
def test_forbidden_import_is_refused(tmp_path, text):
    folder = tmp_path / "strategy_lab" / "tui"
    folder.mkdir(parents=True)
    (folder / "wrong.py").write_text(text, encoding="utf-8")
    assert find_violations(tmp_path)


def test_missing_folder_is_refused(tmp_path):
    assert find_violations(tmp_path) == ["tui folder not found"]


def test_other_commands_do_not_load_the_panel():
    assert (
        loaded_modules("strategy_lab.cli.main", ["textual", "strategy_lab.tui"]) == []
    )


def test_commands_load_the_calculation_libraries_only_when_used():
    heavy = ["numpy", "numba", "duckdb", "scipy"]
    assert loaded_modules("strategy_lab.cli.main", heavy) == []


def test_panel_loads_no_product_layer_beyond_the_configuration():
    refused = [
        f"strategy_lab.{name}" for name in ("api", "cli", "jobs", "mining", "storage")
    ]
    from_config = loaded_modules("strategy_lab.config.load", refused)
    assert loaded_modules("strategy_lab.tui.app", refused) == from_config
    assert loaded_modules("strategy_lab.tui.app", ["numba", "ribs", "duckdb"]) == []
