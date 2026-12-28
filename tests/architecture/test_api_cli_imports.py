import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from api_cli_imports_check import check_api_cli_imports

ROOT = Path(__file__).resolve().parents[2]


def write(root, relative, content=""):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def skeleton(root):
    write(root, "strategy_lab/cli/__init__.py")
    write(root, "strategy_lab/api/__init__.py")
    write(root, "strategy_lab/api_entry.py")


def test_real_src_passes():
    assert check_api_cli_imports(ROOT / "src") == []


def test_clean_sample_passes(tmp_path):
    skeleton(tmp_path)
    write(
        tmp_path,
        "strategy_lab/cli/main.py",
        "from strategy_lab.api_entry import run_api_command\n"
        "from strategy_lab.errors import SlabError\n",
    )
    write(
        tmp_path,
        "strategy_lab/api/app.py",
        "from strategy_lab.errors import SlabError\n"
        "from strategy_lab.api.protection import protect\n",
    )
    write(tmp_path, "strategy_lab/api_entry.py", "value = 1\n")
    assert check_api_cli_imports(tmp_path) == []


def test_api_entry_is_an_allowed_bridge(tmp_path):
    skeleton(tmp_path)
    write(
        tmp_path,
        "strategy_lab/cli/main.py",
        "from strategy_lab.api_entry import run_api_command\n",
    )
    write(
        tmp_path,
        "strategy_lab/api_entry.py",
        "def run():\n    from strategy_lab.api.server import run_api\n",
    )
    assert check_api_cli_imports(tmp_path) == []


def test_helper_named_like_the_bridge_is_not_allowed(tmp_path):
    skeleton(tmp_path)
    write(
        tmp_path,
        "strategy_lab/cli/main.py",
        "from strategy_lab.api_entry_other import run_api\n",
    )
    write(
        tmp_path,
        "strategy_lab/api_entry_other.py",
        "from strategy_lab.api.server import run_api\n",
    )
    violations = check_api_cli_imports(tmp_path)
    assert any(
        "imports api" in item and "api_entry_other" in item for item in violations
    )


def test_reports_only_one_path_per_starting_module(tmp_path):
    skeleton(tmp_path)
    write(tmp_path, "strategy_lab/api/a.py", "value = 1\n")
    write(tmp_path, "strategy_lab/api/b.py", "value = 1\n")
    write(
        tmp_path,
        "strategy_lab/api/__init__.py",
        "from strategy_lab.api import a\nfrom strategy_lab.api import b\n",
    )
    write(tmp_path, "strategy_lab/cli/main.py", "import strategy_lab.api\n")
    assert len(check_api_cli_imports(tmp_path)) == 1


def test_path_through_third_module_is_caught(tmp_path):
    skeleton(tmp_path)
    write(
        tmp_path,
        "strategy_lab/cli/main.py",
        "from strategy_lab.helper import connect\n",
    )
    write(
        tmp_path,
        "strategy_lab/helper.py",
        "from strategy_lab.api.server import run_api\n",
    )
    violations = check_api_cli_imports(tmp_path)
    assert any(
        "strategy_lab/helper.py" in item or "strategy_lab/cli/main.py" in item
        for item in violations
    )
    assert any("imports api" in item for item in violations)


def test_reverse_path_through_third_module_is_caught(tmp_path):
    skeleton(tmp_path)
    write(
        tmp_path,
        "strategy_lab/api/app.py",
        "from strategy_lab.helper import connect\n",
    )
    write(
        tmp_path,
        "strategy_lab/helper.py",
        "from strategy_lab.cli.main import main\n",
    )
    violations = check_api_cli_imports(tmp_path)
    assert any("imports cli" in item for item in violations)


@pytest.mark.parametrize(
    "relative,source,expected",
    [
        (
            "strategy_lab/cli/main.py",
            "from strategy_lab.api.server import run_api\n",
            "imports api via strategy_lab.api.server",
        ),
        (
            "strategy_lab/cli/main.py",
            "import strategy_lab.api\n",
            "imports api via strategy_lab.api",
        ),
        (
            "strategy_lab/cli/main.py",
            "def run():\n    from strategy_lab.api.app import create_app\n",
            "imports api via strategy_lab.api.app",
        ),
        (
            "strategy_lab/cli/main.py",
            "from ..api.server import run_api\n",
            "imports api via strategy_lab.api.server",
        ),
        (
            "strategy_lab/api/app.py",
            "from ..cli.main import main\n",
            "imports cli via strategy_lab.cli.main",
        ),
        (
            "strategy_lab/cli/sub/mod.py",
            "from ...api import app\n",
            "imports api via strategy_lab.api",
        ),
        (
            "strategy_lab/cli/main.py",
            "import importlib\ndef run():\n    importlib.import_module('strategy_lab.api.server')\n",
            "imports api via strategy_lab.api.server",
        ),
        (
            "strategy_lab/cli/main.py",
            "import importlib\nimportlib.import_module('.api.server', package='strategy_lab')\n",
            "imports api via strategy_lab.api.server",
        ),
        (
            "strategy_lab/cli/main.py",
            "import importlib\nimportlib.import_module('.api.server', 'strategy_lab')\n",
            "imports api via strategy_lab.api.server",
        ),
        (
            "strategy_lab/api/app.py",
            "import importlib\nimportlib.import_module('.cli.main', 'strategy_lab')\n",
            "imports cli via strategy_lab.cli.main",
        ),
        (
            "strategy_lab/cli/main.py",
            "def run():\n    return __import__('strategy_lab.api')\n",
            "imports api via strategy_lab.api",
        ),
        (
            "strategy_lab/api/app.py",
            "from strategy_lab.cli.main import main\n",
            "imports cli via strategy_lab.cli.main",
        ),
        (
            "strategy_lab/api/app.py",
            "import strategy_lab.cli\n",
            "imports cli via strategy_lab.cli",
        ),
        (
            "strategy_lab/api/app.py",
            "def run():\n    import strategy_lab.cli.text\n",
            "imports cli via strategy_lab.cli.text",
        ),
        (
            "strategy_lab/api/app.py",
            "import importlib\nimportlib.import_module('strategy_lab.cli')\n",
            "imports cli via strategy_lab.cli",
        ),
    ],
)
def test_bad_import_is_caught(tmp_path, relative, source, expected):
    skeleton(tmp_path)
    write(tmp_path, relative, source)
    violations = check_api_cli_imports(tmp_path)
    assert any(expected in item for item in violations)
