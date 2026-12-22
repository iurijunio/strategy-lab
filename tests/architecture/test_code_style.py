import ast
import io
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ("src", "tests", "scripts")
MAX_LINES = 500


def find_violations(root):
    violations = []
    for folder in FOLDERS:
        files = sorted((root / folder).rglob("*.py"))
        if not files:
            violations.append(f"{folder}: no Python files")
        for path in files:
            text = path.read_text(encoding="utf-8")
            label = path.relative_to(root).as_posix()
            violations.extend(f"{label}:{item}" for item in check_text(text))
    return violations


def check_text(text):
    found = []
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT:
            found.append(f"{token.start[0]}: comment")
    for node in ast.walk(ast.parse(text)):
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            found.append(f"{node.lineno}: docstring")
    lines = len(text.splitlines())
    if lines > MAX_LINES:
        found.append(f"{lines}: file too long")
    return found


def test_code_has_no_comments_docstrings_or_long_files():
    assert find_violations(ROOT) == []


@pytest.mark.parametrize(
    "text,expected",
    [
        ("# note\n", ["1: comment"]),
        ("value = 1  # note\n", ["1: comment"]),
        ('"""module"""\n', ["1: docstring"]),
        ('def run():\n    """text"""\n', ["2: docstring"]),
        ('class Item:\n    "text"\n', ["2: docstring"]),
        ('async def run():\n    """text"""\n', ["2: docstring"]),
        ("value = 1\n'loose text'\n", ["2: docstring"]),
        ("value = 1\n" * (MAX_LINES + 1), [f"{MAX_LINES + 1}: file too long"]),
    ],
)
def test_wrong_samples_are_refused(text, expected):
    assert check_text(text) == expected


@pytest.mark.parametrize(
    "text",
    ["value = '# not a comment'\n", "value = 1\n" * MAX_LINES, ""],
)
def test_right_samples_are_accepted(text):
    assert check_text(text) == []


def test_missing_folder_is_refused(tmp_path):
    for folder in FOLDERS[:-1]:
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "module.py").write_text("value = 1\n", encoding="utf-8")
    assert find_violations(tmp_path) == [f"{FOLDERS[-1]}: no Python files"]
