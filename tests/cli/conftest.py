import json
from pathlib import Path
from typing import Any

import pytest

from strategy_lab.cli.main import main

FACTORY = {"max_parallel_jobs": 1, "max_memory_mb": 1024, "data_path": "data"}


def _snapshot(path: Path) -> dict[str, bytes]:
    return {
        item.relative_to(path).as_posix(): item.read_bytes()
        for item in sorted(path.rglob("*"))
        if item.is_file()
    }


def _write_factory(root: Path, content: Any) -> Path:
    path = root / "configs" / "defaults" / "device.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(json.dumps(content), encoding="utf-8")
    return path


def _write_user(root: Path, content: bytes | str) -> Path:
    path = root / "configs" / "device.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    _write_factory(root, FACTORY)
    defaults = root / "configs" / "defaults"
    before = _snapshot(defaults)
    yield root
    assert _snapshot(defaults) == before


@pytest.fixture
def run(capsys):
    def invoke(argv, root=None):
        code = main(argv, root)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return invoke


@pytest.fixture
def write_user():
    return _write_user


@pytest.fixture
def write_factory():
    return _write_factory


@pytest.fixture
def defaults_snapshot(project):
    def snapshot_now():
        return _snapshot(project / "configs" / "defaults")

    return snapshot_now
