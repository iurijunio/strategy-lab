import json
import shutil
import socket
import sys
from pathlib import Path

import pytest

from strategy_lab.config.paths import project_root

sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(
        project_root() / "configs" / "defaults",
        root / "configs" / "defaults",
    )
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    (root / "configs" / "api.json").write_text(
        json.dumps({"host": "127.0.0.1", "port": port}), encoding="utf-8"
    )
    return root


@pytest.fixture
def api_transport(project):
    from panel_support import api_over

    return api_over(project)


@pytest.fixture(scope="session")
def finished(tmp_path_factory):
    from panel_support import ROOT_DEFAULTS
    from results_multi import build_multi_project

    multi = build_multi_project(tmp_path_factory.mktemp("panel-multi"))
    configs = multi.root / "configs"
    shutil.copyfile(ROOT_DEFAULTS / "api.json", configs / "defaults" / "api.json")
    (configs / "api.json").write_text(json.dumps({"port": 18765}), encoding="utf-8")
    return multi
