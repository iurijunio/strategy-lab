import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TABLE = {
    "prepare": set(),
    "state": set(),
    "screen": set(),
    "manage": {"prepare", "state"},
    "worker": {"prepare", "state", "screen"},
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
    if parts[:2] == ["strategy_lab", "cli"]:
        violations.append(f"{relative}: imports cli via {target}")
        return
    if parts[:2] != ["strategy_lab", "jobs"]:
        return
    if len(parts) < 3:
        violations.append(f"{relative}: imports the jobs root via {target}")
        return
    folder = parts[2]
    if folder not in TABLE:
        violations.append(
            f"{relative}: imports unknown jobs subpackage {folder} via {target}"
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


def check_jobs(root):
    jobs = root / "strategy_lab" / "jobs"
    if not jobs.is_dir():
        return ["jobs folder not found"]
    violations = []
    for path in sorted(jobs.rglob("*")):
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(jobs)
        if path.is_dir():
            if len(relative.parts) == 1:
                if relative.parts[0] not in TABLE:
                    violations.append(f"unknown jobs subfolder: {relative.as_posix()}")
            else:
                violations.append(f"unknown jobs subfolder: {relative.as_posix()}")
    for path in sorted(jobs.iterdir()):
        if path.is_file() and path.suffix == ".py" and path.name != "__init__.py":
            violations.append(f"loose jobs file: {path.name}")
    for sub in TABLE:
        folder = jobs / sub
        if not folder.is_dir():
            violations.append(f"missing jobs subfolder: {sub}")
            continue
        init = folder / "__init__.py"
        if not init.is_file() or init.read_text(encoding="utf-8").strip():
            violations.append(f"missing or non-empty jobs __init__.py: {sub}")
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
    write(root, "strategy_lab/jobs/__init__.py")
    for sub in TABLE:
        write(root, f"strategy_lab/jobs/{sub}/__init__.py")


def test_real_src_passes():
    assert check_jobs(ROOT / "src") == []


def test_clean_sample_passes(tmp_path):
    skeleton(tmp_path)
    write(
        tmp_path,
        "strategy_lab/jobs/worker/loop.py",
        "from strategy_lab.jobs.prepare.setup import prepare_task\n"
        "from strategy_lab.jobs.state.control import TaskCancelled\n"
        "from strategy_lab.jobs.screen.render import render_screen\n",
    )
    write(tmp_path, "strategy_lab/jobs/worker/context.py", "value = 1\n")
    write(tmp_path, "strategy_lab/jobs/prepare/setup.py", "value = 1\n")
    write(tmp_path, "strategy_lab/jobs/state/control.py", "value = 1\n")
    write(tmp_path, "strategy_lab/jobs/screen/render.py", "value = 1\n")
    assert check_jobs(tmp_path) == []


def test_unknown_subfolder_fails(tmp_path):
    skeleton(tmp_path)
    write(tmp_path, "strategy_lab/jobs/extra/__init__.py")
    violations = check_jobs(tmp_path)
    assert any("unknown jobs subfolder: extra" in item for item in violations)


def test_loose_jobs_file_fails(tmp_path):
    skeleton(tmp_path)
    write(tmp_path, "strategy_lab/jobs/helper.py")
    assert check_jobs(tmp_path) == ["loose jobs file: helper.py"]


def test_non_empty_init_fails(tmp_path):
    skeleton(tmp_path)
    write(tmp_path, "strategy_lab/jobs/worker/__init__.py", "value = 1\n")
    assert any(
        "missing or non-empty jobs __init__.py: worker" in item
        for item in check_jobs(tmp_path)
    )


@pytest.mark.parametrize(
    "relative,source,expected",
    [
        (
            "strategy_lab/jobs/manage/start.py",
            "from strategy_lab.cli.main import main\n",
            "imports cli",
        ),
        (
            "strategy_lab/jobs/state/folders.py",
            "import strategy_lab.cli.text\n",
            "imports cli",
        ),
        (
            "strategy_lab/jobs/manage/start.py",
            "from strategy_lab.jobs.worker.loop import run_worker\n",
            "manage imports disallowed subpackage worker",
        ),
        (
            "strategy_lab/jobs/worker/loop.py",
            "from strategy_lab.jobs.manage.start import start_search\n",
            "worker imports disallowed subpackage manage",
        ),
        (
            "strategy_lab/jobs/manage/start.py",
            "from strategy_lab.jobs import manage\n",
            "imports the jobs root",
        ),
        (
            "strategy_lab/jobs/prepare/setup.py",
            "from strategy_lab.jobs.worker.loop import run_worker\n",
            "prepare imports disallowed subpackage worker",
        ),
        (
            "strategy_lab/jobs/state/control.py",
            "from strategy_lab.jobs.prepare.setup import prepare_task\n",
            "state imports disallowed subpackage prepare",
        ),
        (
            "strategy_lab/jobs/screen/render.py",
            "from strategy_lab.jobs.worker.runtime import TaskRuntime\n",
            "screen imports disallowed subpackage worker",
        ),
        (
            "strategy_lab/jobs/worker/loop.py",
            "from strategy_lab.jobs.missing.module import value\n",
            "imports unknown jobs subpackage missing",
        ),
        (
            "strategy_lab/jobs/worker/loop.py",
            "from strategy_lab.jobs import prepare\n",
            "imports the jobs root",
        ),
    ],
)
def test_bad_import_is_caught(tmp_path, relative, source, expected):
    skeleton(tmp_path)
    write(tmp_path, relative, source)
    violations = check_jobs(tmp_path)
    assert any(expected in item for item in violations)
