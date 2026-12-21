import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

ASSETS = ("WIN", "WDO", "MES", "MNQ")
ASSET_RE = re.compile(
    r"(?<![A-Za-z0-9$])(?:"
    + "|".join(re.escape(asset) for asset in ASSETS)
    + r")(?:[A-Z]\d{2,4}|\$[A-Z0-9]+)?(?![A-Za-z0-9$])"
)
TIME_RE = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{4}\b")
CALL_NAMES = {"time", "date", "datetime"}


def string_values(node):
    for _, value in ast.iter_fields(node):
        if isinstance(value, str):
            yield value
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    yield item


def check_string(value, relative, lineno, violations):
    for match in ASSET_RE.finditer(value):
        violations.append(f"{relative}:{lineno}: fixed asset name {match.group(0)}")
    for match in TIME_RE.finditer(value):
        violations.append(f"{relative}:{lineno}: fixed time string {match.group(0)}")
    for match in DATE_RE.finditer(value):
        violations.append(f"{relative}:{lineno}: fixed date string {match.group(0)}")


def call_name(func):
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def is_literal_int(node):
    return isinstance(node, ast.Constant) and type(node.value) is int


def check_call(node, relative, violations):
    name = call_name(node.func)
    if name not in CALL_NAMES:
        return
    values = list(node.args) + [keyword.value for keyword in node.keywords]
    if any(is_literal_int(value) for value in values):
        violations.append(
            f"{relative}:{node.lineno}: fixed {name} call with literal integer"
        )


def check_no_fixed_values(root):
    if not root.exists():
        return [f"source root not found: {root}"]
    files = [
        path for path in sorted(root.rglob("*.py")) if "__pycache__" not in path.parts
    ]
    if not files:
        return [f"no python files found in {root}"]
    violations = []
    for path in files:
        relative = str(path.relative_to(root)).replace("\\", "/")
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            violations.append(f"{relative}: syntax error: {exc.msg}")
            continue
        for node in ast.walk(tree):
            lineno = getattr(node, "lineno", 0)
            for value in string_values(node):
                check_string(value, relative, lineno, violations)
            if isinstance(node, ast.Call):
                check_call(node, relative, violations)
    return violations


def write(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_real_src_passes():
    assert check_no_fixed_values(ROOT / "src") == []


def test_missing_root_fails(tmp_path):
    violations = check_no_fixed_values(tmp_path / "missing")
    assert any("not found" in violation for violation in violations)


def test_empty_root_fails(tmp_path):
    (tmp_path / "empty").mkdir()
    violations = check_no_fixed_values(tmp_path / "empty")
    assert any("no python files" in violation for violation in violations)


@pytest.mark.parametrize(
    "source,expected",
    [
        ('TICK = "WIN"\n', "WIN"),
        ('def run():\n    return "WINZ26"\n', "WIN"),
        ('x = "WIN$N"\n', "WIN"),
        ("WIN_TICK = 1\n", "WIN"),
        ("WDO_RATE = 1\n", "WDO"),
        ("MES_TICK = 1\n", "MES"),
        ('x = "MNQ"\n', "MNQ"),
        ('x = "MESZ26"\n', "MES"),
        ('x = "WDO$N"\n', "WDO"),
    ],
)
def test_asset_samples_fail(tmp_path, source, expected):
    src = tmp_path / "src"
    write(src, "strategy_lab/a.py", source)
    violations = check_no_fixed_values(src)
    assert any(
        "asset" in violation and expected in violation for violation in violations
    )


@pytest.mark.parametrize(
    "source",
    [
        'x = "win32"\n',
        'x = "win_rate"\n',
        "win_rate = 1\n",
        'x = "WINDOWS"\n',
        "WINDOWS = 1\n",
        'x = "TIMES"\n',
        "TIMES = 1\n",
        'x = "WIND"\n',
        'x = "MESH"\n',
        'x = "trade window"\n',
    ],
)
def test_non_asset_samples_pass(tmp_path, source):
    src = tmp_path / "src"
    write(src, "strategy_lab/a.py", source)
    assert check_no_fixed_values(src) == []


@pytest.mark.parametrize(
    "source,expected",
    [
        ('x = "09:00"\n', "09:00"),
        ('x = "9:00"\n', "9:00"),
        ('x = "17:55:00"\n', "17:55:00"),
        ('x = "from 09:00 to 18:00"\n', "09:00"),
    ],
)
def test_time_string_samples_fail(tmp_path, source, expected):
    src = tmp_path / "src"
    write(src, "strategy_lab/a.py", source)
    violations = check_no_fixed_values(src)
    assert any(
        "time" in violation and expected in violation for violation in violations
    )


@pytest.mark.parametrize(
    "source,expected",
    [
        ('x = "2024-01-31"\n', "2024-01-31"),
        ('x = "31/01/2024"\n', "31/01/2024"),
    ],
)
def test_date_string_samples_fail(tmp_path, source, expected):
    src = tmp_path / "src"
    write(src, "strategy_lab/a.py", source)
    violations = check_no_fixed_values(src)
    assert any(
        "date" in violation and expected in violation for violation in violations
    )


@pytest.mark.parametrize(
    "source",
    [
        'x = "ratio 16:9"\n',
        'x = "no time here"\n',
        'x = "2024"\n',
        "x = 900\n",
        'x = "31-01-2024"\n',
    ],
)
def test_non_time_date_samples_pass(tmp_path, source):
    src = tmp_path / "src"
    write(src, "strategy_lab/a.py", source)
    assert check_no_fixed_values(src) == []


@pytest.mark.parametrize(
    "source,expected",
    [
        ("import datetime\ndatetime.time(9, 0)\n", "time"),
        ("from datetime import time\ntime(9, 0)\n", "time"),
        ("from datetime import date\ndate(2024, 1, 31)\n", "date"),
        ("from datetime import datetime\ndatetime(2024, 1, 31, 9, 0)\n", "datetime"),
        ("import datetime\ndatetime.datetime(2024, 1, 31)\n", "datetime"),
        ("from datetime import time\ntime(hour=9)\n", "time"),
        ("def run():\n    import datetime\n    return datetime.time(9)\n", "time"),
    ],
)
def test_literal_date_time_calls_fail(tmp_path, source, expected):
    src = tmp_path / "src"
    write(src, "strategy_lab/a.py", source)
    violations = check_no_fixed_values(src)
    assert any(
        "call" in violation and expected in violation for violation in violations
    )


@pytest.mark.parametrize(
    "source",
    [
        "import time\ntime.sleep(1)\n",
        "from datetime import timedelta\ntimedelta(days=1)\n",
        "import time\ntime.time()\n",
        "from datetime import time\ntime()\n",
        "from datetime import time\ntime(hour)\n",
        "from datetime import date\ndate.today()\n",
        "from datetime import datetime\ndatetime.now()\n",
    ],
)
def test_non_literal_or_other_time_calls_pass(tmp_path, source):
    src = tmp_path / "src"
    write(src, "strategy_lab/a.py", source)
    assert check_no_fixed_values(src) == []
