import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TABLE = {
    "planning": set(),
    "regions": set(),
    "evaluation": {"planning"},
    "search": {"planning", "evaluation", "regions"},
    "files": {"planning", "evaluation", "regions", "search"},
    "families": {"files", "planning", "evaluation"},
}


def target_names(path, root, node):
    parts = list(path.relative_to(root).with_suffix("").parts)
    package = parts[:-1]
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    if node.level:
        drop = node.level - 1
        if drop > len(package):
            return []
        base = package[: len(package) - drop] if drop else package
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


def check_target(relative, own, target, violations):
    parts = target.split(".")
    if parts[:2] != ["strategy_lab", "mining"]:
        return
    if len(parts) < 3:
        violations.append(f"{relative}: imports the mining root via {target}")
        return
    folder = parts[2]
    if folder not in TABLE:
        violations.append(
            f"{relative}: imports unknown mining subpackage {folder} via {target}"
        )
        return
    if folder != own and folder not in TABLE[own]:
        violations.append(
            f"{relative}: {own} imports disallowed subpackage {folder} via {target}"
        )


def check_file(path, root, own, violations):
    relative = "strategy_lab/" + path.relative_to(root / "strategy_lab").as_posix()
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        violations.append(f"{relative}: syntax error: {exc.msg}")
        return
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for target in sorted(set(target_names(path, root, node))):
            check_target(relative, own, target, violations)


def check_mining(root):
    mining = root / "strategy_lab" / "mining"
    if not mining.is_dir():
        return ["mining folder not found"]
    violations = []
    for path in sorted(mining.rglob("*")):
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(mining)
        if path.is_dir():
            if len(relative.parts) == 1:
                if relative.parts[0] not in TABLE:
                    violations.append(
                        f"unknown mining subfolder: {relative.as_posix()}"
                    )
            else:
                violations.append(f"unknown mining subfolder: {relative.as_posix()}")
    for path in sorted(mining.iterdir()):
        if path.is_file() and path.suffix == ".py" and path.name != "__init__.py":
            violations.append(f"loose mining file: {path.name}")
    for sub in TABLE:
        folder = mining / sub
        if not folder.is_dir():
            violations.append(f"missing mining subfolder: {sub}")
            continue
        init = folder / "__init__.py"
        if not init.is_file() or init.read_text(encoding="utf-8").strip():
            violations.append(f"missing or non-empty mining __init__.py: {sub}")
        for path in sorted(folder.glob("*.py")):
            if path.name == "__init__.py":
                continue
            check_file(path, root, sub, violations)
    return violations


def write(root, relative, content=""):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def skeleton(root):
    write(root, "strategy_lab/mining/__init__.py")
    for sub in TABLE:
        write(root, f"strategy_lab/mining/{sub}/__init__.py")


def test_real_src_passes():
    assert check_mining(ROOT / "src") == []


def test_clean_sample_passes(tmp_path):
    skeleton(tmp_path)
    write(
        tmp_path,
        "strategy_lab/mining/planning/plan.py",
        "from strategy_lab.mining.planning.genes import Gene\n"
        "from .values import range_values\n",
    )
    write(tmp_path, "strategy_lab/mining/planning/genes.py", "Gene = 1\n")
    write(tmp_path, "strategy_lab/mining/planning/values.py", "range_values = 1\n")
    write(tmp_path, "strategy_lab/mining/regions/batch.py", "Batch = 1\n")
    write(
        tmp_path,
        "strategy_lab/mining/evaluation/evaluation.py",
        "from strategy_lab.mining.planning.plan import Gene\n",
    )
    write(
        tmp_path,
        "strategy_lab/mining/search/search_round.py",
        "from strategy_lab.mining.planning.plan import Gene\n"
        "from strategy_lab.mining.evaluation.evaluation import Gene\n"
        "from strategy_lab.mining.regions.batch import Batch\n"
        "from strategy_lab.mining.search.cells import CellLayout\n",
    )
    write(tmp_path, "strategy_lab/mining/search/cells.py", "CellLayout = 1\n")
    write(
        tmp_path,
        "strategy_lab/mining/files/round_store.py",
        "from strategy_lab.mining.planning.plan import Gene\n"
        "from strategy_lab.mining.evaluation.evaluation import Gene\n"
        "from strategy_lab.mining.regions.batch import Batch\n"
        "from strategy_lab.mining.search.search_round import Gene\n"
        "from strategy_lab.mining.files.round_writer import RoundWriter\n",
    )
    write(tmp_path, "strategy_lab/mining/files/round_writer.py", "RoundWriter = 1\n")
    write(
        tmp_path,
        "strategy_lab/mining/families/grouping.py",
        "from strategy_lab.mining.files.line_ids import format_line_id\n"
        "from strategy_lab.mining.planning.values import range_values\n"
        "from strategy_lab.mining.evaluation.signal_cache import SignalCache\n",
    )
    assert check_mining(tmp_path) == []


def test_unknown_subfolder_fails(tmp_path):
    skeleton(tmp_path)
    write(tmp_path, "strategy_lab/mining/extra/__init__.py")
    violations = check_mining(tmp_path)
    assert any("unknown mining subfolder: extra" in item for item in violations)


def test_nested_subfolder_fails(tmp_path):
    skeleton(tmp_path)
    write(tmp_path, "strategy_lab/mining/planning/deep/__init__.py")
    violations = check_mining(tmp_path)
    assert any("unknown mining subfolder: planning/deep" in item for item in violations)


def test_loose_mining_file_fails(tmp_path):
    skeleton(tmp_path)
    write(tmp_path, "strategy_lab/mining/genes.py", "value = 1\n")
    violations = check_mining(tmp_path)
    assert violations == ["loose mining file: genes.py"]


def test_non_empty_init_fails(tmp_path):
    skeleton(tmp_path)
    write(tmp_path, "strategy_lab/mining/search/__init__.py", "value = 1\n")
    violations = check_mining(tmp_path)
    assert any(
        "missing or non-empty mining __init__.py: search" in item for item in violations
    )


@pytest.mark.parametrize(
    "relative,source,expected",
    [
        (
            "strategy_lab/mining/planning/plan.py",
            "from strategy_lab.mining.evaluation.evaluation import Gene\n",
            "planning imports disallowed subpackage evaluation",
        ),
        (
            "strategy_lab/mining/regions/near.py",
            "from strategy_lab.mining.planning.genes import Gene\n",
            "regions imports disallowed subpackage planning",
        ),
        (
            "strategy_lab/mining/evaluation/evaluation.py",
            "from strategy_lab.mining.search.cells import CellLayout\n",
            "evaluation imports disallowed subpackage search",
        ),
        (
            "strategy_lab/mining/search/search_round.py",
            "from strategy_lab.mining.files.round_reader import read_round\n",
            "search imports disallowed subpackage files",
        ),
        (
            "strategy_lab/mining/planning/plan.py",
            "from ..search import cells\n",
            "planning imports disallowed subpackage search",
        ),
        (
            "strategy_lab/mining/search/search_round.py",
            "from strategy_lab.mining.genes import decode_solution\n",
            "imports unknown mining subpackage genes",
        ),
        (
            "strategy_lab/mining/families/grouping.py",
            "from strategy_lab.mining.regions.region_batch import RegionBatch\n",
            "families imports disallowed subpackage regions",
        ),
    ],
)
def test_bad_sample_is_caught(tmp_path, relative, source, expected):
    skeleton(tmp_path)
    write(tmp_path, relative, source)
    violations = check_mining(tmp_path)
    assert any(expected in item for item in violations)
