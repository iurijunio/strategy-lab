import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_cycles.py"


def run_check(root, cwd=None, timeout=None):
    command = [sys.executable, str(SCRIPT)]
    if root is not None:
        command.append(str(root))
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        cwd=cwd,
        timeout=timeout,
    )


def write(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def combined(result):
    return result.stdout + result.stderr


def test_two_file_cycle(tmp_path):
    write(tmp_path, "a.py", "import b\n")
    write(tmp_path, "b.py", "import a\n")
    result = run_check(tmp_path)
    assert result.returncode == 1
    assert "a -> b -> a" in combined(result)


def test_three_file_cycle(tmp_path):
    write(tmp_path, "a.py", "import b\n")
    write(tmp_path, "b.py", "import c\n")
    write(tmp_path, "c.py", "import a\n")
    result = run_check(tmp_path)
    assert result.returncode == 1
    assert "a -> b -> c -> a" in combined(result)


def test_relative_import_cycle(tmp_path):
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/a.py", "from . import b\n")
    write(tmp_path, "pkg/b.py", "from . import a\n")
    result = run_check(tmp_path)
    assert result.returncode == 1
    assert "pkg.a -> pkg.b -> pkg.a" in combined(result)


def test_function_level_cycle(tmp_path):
    write(tmp_path, "a.py", "def run():\n    import b\n")
    write(tmp_path, "b.py", "def run():\n    import a\n")
    result = run_check(tmp_path)
    assert result.returncode == 1
    assert "a -> b -> a" in combined(result)


def test_type_checking_cycle(tmp_path):
    write(
        tmp_path,
        "a.py",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import b\n",
    )
    write(tmp_path, "b.py", "import a\n")
    result = run_check(tmp_path)
    assert result.returncode == 1
    assert "a -> b -> a" in combined(result)


def test_clean_tree(tmp_path):
    write(tmp_path, "a.py", "import b\n")
    write(tmp_path, "b.py", "value = 1\n")
    write(tmp_path, "ns/leaf.py", "value = 2\n")
    write(
        tmp_path, "user.py", "from ns.leaf import value\nfrom b import value as other\n"
    )
    result = run_check(tmp_path)
    assert result.returncode == 0
    assert "ok" in combined(result).lower()


def test_package_reexport_not_reported(tmp_path):
    write(tmp_path, "pkg/__init__.py", "from .sub import value\n")
    write(tmp_path, "pkg/sub.py", "value = 1\n")
    write(tmp_path, "app.py", "from pkg import value\n")
    result = run_check(tmp_path)
    assert result.returncode == 0


def test_submodule_importing_own_package_is_cycle(tmp_path):
    write(tmp_path, "pkg/__init__.py", "from .sub import value\nname = 'x'\n")
    write(tmp_path, "pkg/sub.py", "from . import name\nvalue = 1\n")
    result = run_check(tmp_path)
    assert result.returncode == 1
    assert "pkg -> pkg.sub -> pkg" in combined(result)


def test_self_import_is_cycle(tmp_path):
    write(tmp_path, "a.py", "import a\n")
    result = run_check(tmp_path)
    assert result.returncode == 1
    assert "a -> a" in combined(result)


def test_layered_dag_finishes(tmp_path):
    for layer in range(12):
        for index in range(6):
            if layer < 11:
                body = "".join(
                    f"import layer_{layer + 1:02d}_m{other}\n" for other in range(6)
                )
            else:
                body = "value = 1\n"
            write(tmp_path, f"layer_{layer:02d}_m{index}.py", body)
    result = run_check(tmp_path, timeout=20)
    assert result.returncode == 0


def test_sibling_import_not_cycle_relative(tmp_path):
    write(tmp_path, "pkg/__init__.py", "from .load import x\n")
    write(tmp_path, "pkg/load.py", "from .errors import y\nx = 1\n")
    write(tmp_path, "pkg/errors.py", "y = 1\n")
    result = run_check(tmp_path)
    assert result.returncode == 0


def test_sibling_import_not_cycle_absolute(tmp_path):
    write(tmp_path, "pkg/__init__.py", "from .load import x\n")
    write(tmp_path, "pkg/load.py", "from pkg.errors import y\nx = 1\n")
    write(tmp_path, "pkg/errors.py", "y = 1\n")
    result = run_check(tmp_path)
    assert result.returncode == 0


def test_submodule_import_does_not_add_package_edge(tmp_path):
    write(tmp_path, "pkg/__init__.py", "from .load import x\n")
    write(tmp_path, "pkg/load.py", "from . import errors\nx = 1\n")
    write(tmp_path, "pkg/errors.py", "y = 1\n")
    result = run_check(tmp_path)
    assert result.returncode == 0


def test_missing_root_fails(tmp_path):
    result = run_check(tmp_path / "missing")
    assert result.returncode != 0
    assert "missing" in combined(result)


def test_empty_root_fails(tmp_path):
    result = run_check(tmp_path)
    assert result.returncode != 0
    assert "no python files" in combined(result).lower()


def test_syntax_error_fails(tmp_path):
    write(tmp_path, "broken.py", "def broken(:\n")
    result = run_check(tmp_path)
    assert result.returncode != 0
    assert "syntax" in combined(result).lower()


def test_default_root_uses_script_location(tmp_path):
    result = run_check(None, cwd=tmp_path)
    assert result.returncode == 0


def test_real_src_passes():
    result = run_check(ROOT / "src")
    assert result.returncode == 0
    assert "ok" in combined(result).lower()
