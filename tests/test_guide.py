import ast
import re
from argparse import ArgumentParser, _SubParsersAction
from collections.abc import Iterator
from pathlib import Path

import pytest

from strategy_lab.cli.main import _build_parser
from strategy_lab.config.models import CONFIG_MODELS, InstrumentSheet, StrategyConfig

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ROOT / "guide" / "commands.md"
CONFIGURATION = ROOT / "guide" / "configuration.md"
PAGES = [ROOT / "README.md", *sorted((ROOT / "guide").glob("*.md"))]


def leaf_commands(parser: ArgumentParser) -> Iterator[str]:
    groups = [a for a in parser._actions if isinstance(a, _SubParsersAction)]
    if not groups:
        yield parser.prog
    for group in groups:
        for child in group.choices.values():
            yield from leaf_commands(child)


def error_codes(source: Path) -> set[str]:
    codes = set()
    for path in source.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "SlabError"
            ):
                code = node.args[0]
                assert isinstance(code, ast.Constant), f"{path}:{node.lineno}"
                codes.add(code.value)
    return codes


def test_every_command_is_documented():
    text = COMMANDS.read_text(encoding="utf-8")
    commands = set(leaf_commands(_build_parser()))
    assert "slab doctor" in commands
    assert {c for c in commands if not re.search(rf"`{c}[ `]", text)} == set()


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
