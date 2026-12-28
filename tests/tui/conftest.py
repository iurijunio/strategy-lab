import json
import shutil
import socket
import sys
from pathlib import Path

import httpx
import pytest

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
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    (root / "configs" / "api.json").write_text(
        json.dumps({"host": "127.0.0.1", "port": port}), encoding="utf-8"
    )
    return root


@pytest.fixture
def api_transport(project):
    class IdleWorker:
        pid = 0

        def is_alive(self):
            return True

        def exit_result(self):
            return None

        def stop(self):
            pass

    app = create_app(
        project, allowed_origins=(), worker_opener=lambda root: IdleWorker()
    )
    return httpx.ASGITransport(app=app)
