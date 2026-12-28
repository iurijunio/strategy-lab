import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

LOADED_CHILD = r"""
import json
import sys

side = sys.argv[1]
if side == "cli":
    import strategy_lab.cli.main
    bad = sorted(
        name
        for name in sys.modules
        if name == "strategy_lab.api" or name.startswith("strategy_lab.api.")
    )
else:
    import strategy_lab.api.app
    import strategy_lab.api.server
    bad = sorted(
        name
        for name in sys.modules
        if name == "strategy_lab.cli" or name.startswith("strategy_lab.cli.")
    )
print("LOADED:" + json.dumps(bad))
"""


def loaded_modules(side):
    result = subprocess.run(
        [sys.executable, "-c", LOADED_CHILD, side],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    marker = [line for line in result.stdout.splitlines() if line.startswith("LOADED:")]
    assert marker, result.stdout
    return json.loads(marker[-1][len("LOADED:") :])


def test_cli_import_does_not_load_api_modules():
    assert loaded_modules("cli") == []


def test_api_import_does_not_load_cli_modules():
    assert loaded_modules("api") == []
