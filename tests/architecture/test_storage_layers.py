import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TABLE = {
    "queue": set(),
    "candles": {"queue"},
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


def check_target(relative, own, target, root_names, violations):
    parts = target.split(".")
    if parts[:2] == ["strategy_lab", "mining"]:
        violations.append(f"{relative}: storage imports mining via {target}")
        return
    if parts[:2] != ["strategy_lab", "storage"]:
        return
    if len(parts) == 2:
        return
    rest = parts[2:]
    if own is None:
        if rest[0] not in root_names:
            violations.append(
                f"{relative}: storage root imports subpackage {rest[0]} via {target}"
            )
        return
    allowed = {own} | TABLE[own] | root_names
    if rest[0] not in allowed:
        violations.append(
            f"{relative}: {own} imports disallowed package {rest[0]} via {target}"
        )


def check_storage(root):
    storage = root / "strategy_lab" / "storage"
    if not storage.is_dir():
        return ["storage folder not found"]
    violations = []
    for child in sorted(storage.iterdir()):
        if child.name == "__pycache__":
            continue
        if child.is_dir() and child.name not in TABLE:
            violations.append(f"unknown storage subfolder: {child.name}")
    for folder_name in sorted(TABLE):
        folder = storage / folder_name
        if not folder.is_dir():
            violations.append(f"missing storage subfolder: {folder_name}")
            continue
        init = folder / "__init__.py"
        if not init.is_file() or init.read_text(encoding="utf-8").strip():
            violations.append(
                f"missing or non-empty storage __init__.py: {folder_name}"
            )
    root_names = {
        path.stem for path in storage.glob("*.py") if path.name != "__init__.py"
    }
    for path in sorted(storage.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        relative = "strategy_lab/" + path.relative_to(root / "strategy_lab").as_posix()
        parts = path.relative_to(storage).parts
        own = parts[0] if len(parts) > 1 else None
        if own is not None and own not in TABLE:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            violations.append(f"{relative}: syntax error: {exc.msg}")
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for target in sorted(set(target_names(path, root, node))):
                check_target(relative, own, target, root_names, violations)
    return violations


def write(root, relative, content=""):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def skeleton(root):
    write(root, "strategy_lab/storage/__init__.py")
    write(root, "strategy_lab/storage/database.py")
    write(root, "strategy_lab/storage/schema.py")
    for folder in TABLE:
        write(root, f"strategy_lab/storage/{folder}/__init__.py")


def test_real_src_passes():
    assert check_storage(ROOT / "src") == []


def test_clean_sample_passes(tmp_path):
    skeleton(tmp_path)
    write(
        tmp_path,
        "strategy_lab/storage/database.py",
        "from strategy_lab.storage.schema import MIGRATIONS\n",
    )
    write(
        tmp_path,
        "strategy_lab/storage/queue/models.py",
        "value = 1\n",
    )
    write(
        tmp_path,
        "strategy_lab/storage/queue/tasks.py",
        "from strategy_lab.storage.database import open_database\n"
        "from strategy_lab.storage.queue.models import CandleFileRef\n",
    )
    write(
        tmp_path,
        "strategy_lab/storage/candles/maintenance.py",
        "from strategy_lab.storage.candles.reader import read\n"
        "from strategy_lab.storage.queue.candle_files import is_candle_file_in_use\n",
    )
    write(
        tmp_path,
        "strategy_lab/storage/candles/reader.py",
        "value = 1\n",
    )
    assert check_storage(tmp_path) == []


def test_unknown_subfolder_fails(tmp_path):
    skeleton(tmp_path)
    write(tmp_path, "strategy_lab/storage/extra/__init__.py")
    assert check_storage(tmp_path) == ["unknown storage subfolder: extra"]


def test_missing_subfolder_fails(tmp_path):
    skeleton(tmp_path)
    for path in (tmp_path / "strategy_lab/storage/queue").iterdir():
        path.unlink()
    (tmp_path / "strategy_lab/storage/queue").rmdir()
    assert check_storage(tmp_path) == ["missing storage subfolder: queue"]


def test_non_empty_init_fails(tmp_path):
    skeleton(tmp_path)
    write(tmp_path, "strategy_lab/storage/queue/__init__.py", "value = 1\n")
    _storage_violation(tmp_path, "non-empty storage __init__.py: queue")


def _storage_violation(root, text):
    violations = check_storage(root)
    assert any(text in item for item in violations)


@pytest.mark.parametrize(
    "relative,source,expected",
    [
        (
            "strategy_lab/storage/queue/tasks.py",
            "from strategy_lab.storage.candles.reader import read\n",
            "queue imports disallowed package candles",
        ),
        (
            "strategy_lab/storage/database.py",
            "from strategy_lab.storage.queue.tasks import create_task\n",
            "storage root imports subpackage queue",
        ),
        (
            "strategy_lab/storage/candles/reader.py",
            "from strategy_lab.storage.other import thing\n",
            "candles imports disallowed package other",
        ),
        (
            "strategy_lab/storage/queue/tasks.py",
            "from ..candles import maintenance\n",
            "queue imports disallowed package candles",
        ),
        (
            "strategy_lab/storage/queue/tasks.py",
            "from strategy_lab.mining.files.round_summary import RoundSummary\n",
            "storage imports mining",
        ),
    ],
)
def test_bad_import_is_caught(tmp_path, relative, source, expected):
    skeleton(tmp_path)
    write(tmp_path, relative, source)
    violations = check_storage(tmp_path)
    assert any(expected in item for item in violations)
