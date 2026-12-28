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
def fake_worker_opener():
    class IdleWorker:
        pid = 0

        def is_alive(self):
            return True

        def exit_result(self):
            return None

        def stop(self):
            pass

    def open_worker(root):
        return IdleWorker()

    return open_worker


@pytest.fixture
def make_app(project, fake_worker_opener):
    def build(
        allowed_origins=(),
        src_root=None,
        worker_opener=None,
        watcher_clock=None,
        watcher_interval=3.0,
    ):
        if worker_opener is None:
            worker_opener = fake_worker_opener
        return create_app(
            project,
            allowed_origins=allowed_origins,
            src_root=src_root,
            worker_opener=worker_opener,
            watcher_clock=watcher_clock,
            watcher_interval=watcher_interval,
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


@pytest.fixture(scope="session")
def api_multi(tmp_path_factory):
    jobs_tests = Path(__file__).resolve().parents[1] / "jobs"
    if str(jobs_tests) not in sys.path:
        sys.path.insert(0, str(jobs_tests))
    from results_multi import build_multi_project

    return build_multi_project(tmp_path_factory.mktemp("api-multi"))
