import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

TABLE = {
    "instruments": set(),
    "contracts": {"instruments"},
    "candles": {"instruments"},
    "engine": {"instruments", "contracts"},
    "strategies": {"engine", "instruments", "contracts"},
    "conformance": {"engine", "instruments", "contracts"},
}

FOLDERS = sorted(TABLE)

CHILD = """
import importlib
import pathlib
import sys

tmp = pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tmp))
sys.path.append(sys.argv[2])
current = None
try:
    for name in sys.argv[3:]:
        current = name
        importlib.import_module(name)
except Exception as exc:
    print(f"import failed for {current}: {exc.__class__.__name__}: {exc}", file=sys.stderr)
    sys.exit(1)
for name, module in sorted(sys.modules.items()):
    if name == "trading_core" or name.startswith("trading_core."):
        file = getattr(module, "__file__", None)
        if file is None:
            continue
        path = pathlib.Path(file).resolve()
        if path != tmp and tmp not in path.parents:
            print(f"leaked module {name} from {path}", file=sys.stderr)
            sys.exit(2)
"""


def dependency_closure(name):
    seen = set()
    stack = [name]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(TABLE.get(current, set()))
    return seen


def module_names(folder):
    names = {"trading_core." + folder.name}
    for path in sorted(folder.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        parts = list(path.relative_to(folder.parent).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        names.add("trading_core." + ".".join(parts))
    return sorted(names)


def isolated_violations(core, folder, site_packages):
    names = module_names(folder)
    with tempfile.TemporaryDirectory() as raw:
        temp = Path(raw)
        for dep in sorted(dependency_closure(folder.name)):
            source = core / dep
            if not source.is_dir():
                continue
            shutil.copytree(
                source,
                temp / "trading_core" / dep,
                ignore=shutil.ignore_patterns("__pycache__"),
            )
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-c",
                CHILD,
                str(temp),
                site_packages,
                *names,
            ],
            capture_output=True,
            text=True,
        )
    if result.returncode == 0:
        return []
    lines = (result.stderr or result.stdout).strip().splitlines()
    detail = lines[-1] if lines else f"exit code {result.returncode}"
    return [f"{folder.name}: isolated import failed: {detail}"]


def check_isolated_folders(root):
    if not root.exists():
        return [f"source root not found: {root}"]
    files = [path for path in root.rglob("*.py") if "__pycache__" not in path.parts]
    if not files:
        return [f"no python files found in {root}"]
    core = root / "trading_core"
    if not core.is_dir():
        return [f"trading_core folder not found in {root}"]
    folders = sorted(
        path for path in core.iterdir() if path.is_dir() and path.name != "__pycache__"
    )
    if not folders:
        return [f"no trading_core folders found in {root}"]
    site_packages = sysconfig.get_paths()["purelib"]
    violations = []
    for folder in folders:
        violations.extend(isolated_violations(core, folder, site_packages))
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
    assert check_isolated_folders(ROOT / "src") == []


def test_missing_root_fails(tmp_path):
    violations = check_isolated_folders(tmp_path / "missing")
    assert any("not found" in violation for violation in violations)


def test_empty_root_fails(tmp_path):
    (tmp_path / "empty").mkdir()
    violations = check_isolated_folders(tmp_path / "empty")
    assert any("no python files" in violation for violation in violations)


def test_clean_sample_passes(tmp_path):
    src = tmp_path / "src"
    write_all_folders(src)
    write(
        src,
        "trading_core/instruments/model.py",
        "from pydantic import BaseModel\nclass Instrument(BaseModel):\n    tick: int\n",
    )
    write(
        src,
        "trading_core/contracts/param.py",
        "from trading_core.instruments import model\n",
    )
    write(
        src,
        "trading_core/candles/reader.py",
        "from trading_core import instruments\n",
    )
    write(
        src,
        "trading_core/engine/kernel.py",
        "from trading_core.contracts import param\nfrom .. import instruments\n",
    )
    write(
        src,
        "trading_core/strategies/rules.py",
        "from trading_core.engine import kernel\nfrom trading_core import contracts\n",
    )
    write(
        src,
        "trading_core/conformance/compare.py",
        "from trading_core import engine\nfrom trading_core.contracts import param\n",
    )
    assert check_isolated_folders(src) == []


def test_undeclared_sibling_from_real_src_fails(tmp_path):
    src = tmp_path / "src"
    write(src, "trading_core/instruments/__init__.py", "")
    write(src, "trading_core/instruments/bad.py", "import trading_core.engine\n")
    violations = check_isolated_folders(src)
    assert any(
        "instruments" in violation and "trading_core.engine" in violation
        for violation in violations
    )


def test_undeclared_sibling_copied_tree_fails(tmp_path):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/instruments/bad.py", "from trading_core import engine\n")
    violations = check_isolated_folders(src)
    assert any(
        "instruments" in violation and "engine" in violation for violation in violations
    )


def test_strategy_lab_import_fails(tmp_path):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "strategy_lab/config/__init__.py", "value = 1\n")
    write(src, "trading_core/contracts/leak.py", "import strategy_lab.config\n")
    violations = check_isolated_folders(src)
    assert any(
        "contracts" in violation and "strategy_lab" in violation
        for violation in violations
    )


def test_submodule_files_are_imported(tmp_path):
    src = tmp_path / "src"
    write_all_folders(src)
    write(src, "trading_core/instruments/bad.py", "import trading_core.engine\n")
    violations = check_isolated_folders(src)
    assert any("instruments.bad" in violation for violation in violations)
