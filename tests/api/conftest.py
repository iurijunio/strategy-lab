import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from strategy_lab.api.app import create_app
from strategy_lab.config.paths import project_root

sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(
        project_root() / "configs" / "defaults",
        root / "configs" / "defaults",
    )
    return root


@pytest.fixture
def make_app(project):
    def build(allowed_origins=(), src_root=None):
        return create_app(
            project,
            allowed_origins=allowed_origins,
            src_root=src_root,
        )

    return build


@pytest.fixture
def snapshot():
    def take(root):
        result = {}
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root).as_posix()
            if path.is_file():
                result[relative] = path.read_bytes()
            elif path.is_dir():
                result[relative] = "dir"
        return result

    return take


@pytest.fixture
def client(make_app):
    with TestClient(make_app(), base_url="http://127.0.0.1") as test_client:
        yield test_client
