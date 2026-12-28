import ast
import re
from argparse import ArgumentParser, _SubParsersAction
from collections.abc import Iterator
from pathlib import Path

import pytest

from strategy_lab.api.app import create_app
from strategy_lab.cli.main import _build_parser
from strategy_lab.config.models import CONFIG_MODELS, InstrumentSheet, StrategyConfig

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ROOT / "guide" / "commands.md"
CONFIGURATION = ROOT / "guide" / "configuration.md"
PAGES = [ROOT / "README.md", *sorted((ROOT / "guide").glob("*.md"))]
API_GUIDES = sorted((ROOT / "guide").glob("api*.md"))
API_ROUTE_TOKEN = re.compile(
    r"`((?:GET|POST|PATCH|PUT|DELETE) (/(?:api/v1/|openapi\.json)[^\s?`]*))"
)


def leaf_commands(parser: ArgumentParser) -> Iterator[str]:
    groups = [a for a in parser._actions if isinstance(a, _SubParsersAction)]
    if not groups:
        yield parser.prog
    for group in groups:
        for child in group.choices.values():
            yield from leaf_commands(child)


DYNAMIC_CODE_CALLERS = {
    (
        "strategy_lab/platform/file_lock.py",
        "file_lock",
        "SlabError",
        "arg0",
        "code",
    ),
    (
        "strategy_lab/jobs/state/control.py",
        "settle_running",
        "change_state",
        "failure_code",
        "failure_code",
    ),
    (
        "strategy_lab/jobs/state/control.py",
        "finish_failure",
        "settle_running",
        "failure_code",
        "code",
    ),
    (
        "strategy_lab/jobs/worker/runner.py",
        "run_task",
        "finish_failure",
        "arg2",
        "exc.code",
    ),
    (
        "strategy_lab/mining/files/results_sql.py",
        "load_round_into_results",
        "SlabError",
        "arg0",
        "exc.code",
    ),
    (
        "strategy_lab/jobs/manage/line.py",
        "_round_error",
        "SlabError",
        "arg0",
        "exc.code",
    ),
    (
        "strategy_lab/jobs/manage/line_process.py",
        "_error_from_child",
        "SlabError",
        "arg0",
        "code",
    ),
    (
        "strategy_lab/api/attempts.py",
        "delete_attempts_route",
        "SlabError",
        "arg0",
        "exc.code",
    ),
    (
        "strategy_lab/api/results.py",
        "_with_hint",
        "SlabError",
        "arg0",
        "error.code",
    ),
}
POSITIONAL_CODE_ARGS = {"file_lock": 1, "finish_failure": 2}
KEYWORD_CODE_ARGS = {
    "file_lock": {"code"},
    "finish_failure": {"code"},
    "change_state": {"failure_code"},
    "settle_running": {"failure_code"},
}


class _ErrorCodeScanner(ast.NodeVisitor):
    def __init__(self, relative: str, codes: set[str]):
        self.relative = relative
        self.codes = codes
        self.functions: list[str] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.functions.append(node.name)
        self.generic_visit(node)
        self.functions.pop()

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name):
            name = node.func.id
            enclosing = self.functions[-1] if self.functions else None
            if name == "SlabError" and node.args:
                self._check(node, name, "arg0", node.args[0], enclosing)
            index = POSITIONAL_CODE_ARGS.get(name)
            if index is not None and len(node.args) > index:
                self._check(node, name, f"arg{index}", node.args[index], enclosing)
            allowed = KEYWORD_CODE_ARGS.get(name, set())
            for keyword in node.keywords:
                if keyword.arg in allowed:
                    self._check(node, name, keyword.arg, keyword.value, enclosing)
        self.generic_visit(node)

    def _check(self, node, call, kind, value, enclosing) -> None:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            self.codes.add(value.value)
            return
        key = (self.relative, enclosing, call, kind, ast.unparse(value))
        if key not in DYNAMIC_CODE_CALLERS:
            raise AssertionError(
                f"{self.relative}:{node.lineno}: {call} {kind} "
                f"{ast.unparse(value)} cannot be verified against the guide"
            )


def error_codes(source: Path) -> set[str]:
    codes: set[str] = set()
    for path in source.rglob("*.py"):
        relative = path.relative_to(source).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "file_lock":
                positional = node.args.args[-len(node.args.defaults) :]
                pairs = list(zip(positional, node.args.defaults))
                pairs += list(zip(node.args.kwonlyargs, node.args.kw_defaults))
                for name, default in pairs:
                    if (
                        name.arg == "code"
                        and isinstance(default, ast.Constant)
                        and isinstance(default.value, str)
                    ):
                        codes.add(default.value)
        _ErrorCodeScanner(relative, codes).visit(tree)
    return codes


def test_every_command_is_documented():
    text = COMMANDS.read_text(encoding="utf-8")
    commands = set(leaf_commands(_build_parser()))
    assert "slab doctor" in commands
    assert {c for c in commands if not re.search(rf"`{c}[ `]", text)} == set()


def test_configuration_guide_states_binary_megabyte():
    text = CONFIGURATION.read_text(encoding="utf-8")
    assert "1024 * 1024" in text


def test_error_codes_requires_dynamic_codes_to_be_listed(tmp_path):
    source = tmp_path / "src"
    path = source / "app.py"
    path.parent.mkdir()
    path.write_text(
        "def run(code):\n    raise SlabError(code, 'message', 'hint')\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="cannot be verified"):
        error_codes(source)


def test_error_codes_collects_finish_failure_positional_code(tmp_path):
    source = tmp_path / "src"
    path = source / "app.py"
    path.parent.mkdir()
    path.write_text(
        "def run(data, task):\n"
        "    return finish_failure(data, task, 'made_up', 'message')\n",
        encoding="utf-8",
    )
    assert "made_up" in error_codes(source)


def test_error_codes_collects_file_lock_positional_code(tmp_path):
    source = tmp_path / "src"
    path = source / "app.py"
    path.parent.mkdir()
    path.write_text(
        "def run(lock):\n    with file_lock(lock, 'made_up'):\n        pass\n",
        encoding="utf-8",
    )
    assert "made_up" in error_codes(source)


def test_error_codes_checks_enclosing_function_for_dynamic_codes(tmp_path):
    source = tmp_path / "src"
    path = source / "strategy_lab" / "platform" / "file_lock.py"
    path.parent.mkdir(parents=True)
    path.write_text(
        "def other(code):\n    raise SlabError(code, 'message', 'hint')\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="cannot be verified"):
        error_codes(source)


def test_error_codes_match_the_guide():
    text = COMMANDS.read_text(encoding="utf-8").split("## Error codes")[1]
    documented = set(re.findall(r"^\| `(\w+)` \|", text, re.MULTILINE))
    assert documented == error_codes(ROOT / "src")


@pytest.mark.parametrize(
    ("name", "model"),
    [
        *[(name, CONFIG_MODELS[name]) for name in sorted(CONFIG_MODELS)],
        ("instruments/<name>", InstrumentSheet),
        ("strategies/<name>", StrategyConfig),
    ],
)
def test_configuration_fields_match_the_guide(name, model):
    text = CONFIGURATION.read_text(encoding="utf-8")
    section = text.split(f"## `{name}`")[1].split("\n## ")[0]
    documented = set(re.findall(r"^\| `(\w+)` \|", section, re.MULTILINE))
    assert documented == set(model.model_fields)


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_links_point_to_existing_files(page):
    links = re.findall(r"\]\((?!https?:)([^)#]+)", page.read_text(encoding="utf-8"))
    assert [link for link in links if not (page.parent / link).exists()] == []


def test_every_api_route_is_documented(tmp_path):
    app = create_app(tmp_path)
    routes = {
        f"{method.upper()} {path}"
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if method.lower() in {"get", "post", "patch", "put", "delete"}
    } | {"GET /openapi.json"}
    documented = {
        match.group(1)
        for page in API_GUIDES
        for match in API_ROUTE_TOKEN.finditer(page.read_text(encoding="utf-8"))
    }
    assert documented == routes
