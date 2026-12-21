import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

TABLE = {
    "instruments": set(),
    "contracts": {"instruments"},
    "candles": {"instruments"},
    "engine": {"instruments", "contracts"},
    "strategies": {"engine", "instruments", "contracts"},
    "conformance": {"engine", "instruments", "contracts"},
}

FORBIDDEN = {
    "aiohttp",
    "ftplib",
    "http",
    "httpx",
    "imaplib",
    "poplib",
    "requests",
    "smtplib",
    "socket",
    "socketserver",
    "sqlite3",
    "ssl",
    "urllib",
    "urllib3",
    "websockets",
    "xmlrpc",
}

FOLDERS = sorted(TABLE)


def python_files(root):
    return sorted(
        path for path in root.rglob("*.py") if "__pycache__" not in path.parts
    )


def import_targets(path, root, node):
    parts = list(path.relative_to(root).with_suffix("").parts)
    package = parts[:-1]
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if node.level:
        drop = node.level - 1
        base = package[:-drop] if drop else package
    else:
        base = []
    module = node.module.split(".") if node.module else []
    module_parts = base + module
    targets = []
    if module_parts:
        targets.append(".".join(module_parts))
    for alias in node.names:
        if alias.name == "*":
            continue
        if module_parts:
            targets.append(".".join(module_parts + [alias.name]))
        else:
            targets.append(alias.name)
    return targets


def check_target(relative, own_folder, target, violations):
    parts = target.split(".")
    if parts[0] == "strategy_lab":
        violations.append(f"{relative}: trading_core imports strategy_lab via {target}")
        return
    if parts[0] in FORBIDDEN:
        violations.append(
            f"{relative}: trading_core imports forbidden module {parts[0]}"
        )
        return
    if parts[0] != "trading_core" or len(parts) < 2:
        return
    folder = parts[1]
    if folder == own_folder:
        return
    if folder not in TABLE:
        violations.append(f"{relative}: {own_folder} imports unknown folder {folder}")
        return
    if folder not in TABLE.get(own_folder, set()):
        violations.append(
            f"{relative}: {own_folder} imports disallowed folder {folder}"
        )


def check_imports(root):
    if not root.exists():
        return [f"source root not found: {root}"]
    files = python_files(root)
    if not files:
        return [f"no python files found in {root}"]
    violations = []
    core = root / "trading_core"
    if not core.is_dir():
        return [f"trading_core folder not found in {root}"]
    if (core / "__init__.py").exists():
        violations.append("trading_core/__init__.py must not exist")
    for folder in FOLDERS:
        if not (core / folder / "__init__.py").is_file():
            violations.append(f"missing trading_core folder: {folder}")
    for child in sorted(core.iterdir()):
        if child.name in {"__init__.py", "__pycache__"}:
            continue
        if child.is_file():
            if child.suffix == ".py":
                violations.append(f"loose file in trading_core: {child.name}")
            continue
        if child.name not in TABLE:
            violations.append(f"unknown trading_core folder: {child.name}")
    for path in files:
        relative = str(path.relative_to(root)).replace("\\", "/")
        parts = list(path.relative_to(root).parts)
        if parts[0] != "trading_core" or len(parts) < 2:
            continue
        own_folder = parts[1] if len(parts) > 2 else None
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            violations.append(f"{relative}: syntax error: {exc.msg}")
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for target in import_targets(path, root, node):
                check_target(relative, own_folder, target, violations)
    return violations


def write(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def write_all_folders(root):
    for folder in FOLDERS:
        write(root, f"trading_core/{folder}/__init__.py", "")


def test_real_src_passes():
    assert check_imports(ROOT / "src") == []


def test_missing_root_fails(tmp_path):
    violations = check_imports(tmp_path / "missing")
    assert any("not found" in violation for violation in violations)


def test_empty_root_fails(tmp_path):
    (tmp_path / "empty").mkdir()
    violations = check_imports(tmp_path / "empty")
    assert any("no python files" in violation for violation in violations)


def test_clean_tree_passes(tmp_path):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/instruments/model.py", "from pydantic import BaseModel\n")
    write(
        src,
        "trading_core/contracts/param.py",
        "from trading_core.instruments import model\n",
    )
    write(
        src, "trading_core/candles/reader.py", "from trading_core import instruments\n"
    )
    write(
        src, "trading_core/engine/kernel.py", "import json\nfrom .. import contracts\n"
    )
    write(
        src,
        "trading_core/strategies/rules.py",
        "from trading_core.engine import kernel\nfrom trading_core.instruments import model\n",
    )
    write(
        src,
        "trading_core/conformance/compare.py",
        "from trading_core.contracts import param\nfrom trading_core import engine\n",
    )
    write(
        src,
        "strategy_lab/engine_runner.py",
        "from trading_core import engine\nimport trading_core.conformance.compare\n",
    )
    assert check_imports(src) == []


@pytest.mark.parametrize(
    "relative,source,expected",
    [
        (
            "trading_core/instruments/a.py",
            "import trading_core.contracts\n",
            "contracts",
        ),
        (
            "trading_core/instruments/a.py",
            "from trading_core import engine\n",
            "engine",
        ),
        ("trading_core/contracts/a.py", "import trading_core.candles\n", "candles"),
        ("trading_core/candles/a.py", "from .. import engine\n", "engine"),
        (
            "trading_core/engine/a.py",
            "def run():\n    from trading_core.strategies import rules\n",
            "strategies",
        ),
        (
            "trading_core/strategies/a.py",
            "from trading_core import conformance\n",
            "conformance",
        ),
        (
            "trading_core/conformance/a.py",
            "import trading_core.strategies\n",
            "strategies",
        ),
    ],
)
def test_disallowed_trading_core_import_fails(tmp_path, relative, source, expected):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, relative, source)
    violations = check_imports(src)
    assert any(expected in violation for violation in violations)


def test_relative_import_across_folders_fails(tmp_path):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/instruments/sub/deep.py", "from ...engine import kernel\n")
    violations = check_imports(src)
    assert any("engine" in violation for violation in violations)


def test_trading_core_importing_strategy_lab_fails(tmp_path):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/instruments/a.py", "from strategy_lab import config\n")
    violations = check_imports(src)
    assert any("strategy_lab" in violation for violation in violations)


@pytest.mark.parametrize("module", sorted(FORBIDDEN))
def test_forbidden_module_fails(tmp_path, module):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/candles/net.py", f"import {module}\n")
    violations = check_imports(src)
    assert any(module in violation for violation in violations)


@pytest.mark.parametrize(
    "source,module",
    [
        ("import urllib.request\n", "urllib"),
        ("from http.server import BaseHTTPRequestHandler\n", "http"),
        ("def run():\n    import sqlite3\n", "sqlite3"),
    ],
)
def test_forbidden_submodule_and_function_level_import_fails(tmp_path, source, module):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/engine/a.py", source)
    violations = check_imports(src)
    assert any(module in violation for violation in violations)


def test_root_init_fails(tmp_path):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/__init__.py", "")
    violations = check_imports(src)
    assert any("__init__.py" in violation for violation in violations)


def test_unknown_folder_fails(tmp_path):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/weird/thing.py", "value = 1\n")
    violations = check_imports(src)
    assert any("weird" in violation for violation in violations)


@pytest.mark.parametrize("folder", FOLDERS)
def test_missing_folder_fails(tmp_path, folder):
    src = tmp_path / "src"
    write_all_folders(src)
    (src / "trading_core" / folder / "__init__.py").unlink()
    violations = check_imports(src)
    assert violations == [f"missing trading_core folder: {folder}"]


def test_loose_file_in_trading_core_fails(tmp_path):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/loose.py", "value = 1\n")
    write(src, "trading_core/AGENTS.md", "")
    violations = check_imports(src)
    assert violations == ["loose file in trading_core: loose.py"]


@pytest.mark.parametrize("module", ["ftplib", "smtplib", "aiohttp"])
def test_less_common_network_module_fails(tmp_path, module):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/candles/net.py", f"import {module}\n")
    violations = check_imports(src)
    assert any(module in violation for violation in violations)


def test_missing_trading_core_fails(tmp_path):
    src = tmp_path / "src"
    write(src, "strategy_lab/cli/main.py", "value = 1\n")
    violations = check_imports(src)
    assert any("trading_core" in violation for violation in violations)
