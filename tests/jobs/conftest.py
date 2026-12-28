import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture(autouse=True)
def isolated_duckdb_temp(monkeypatch, tmp_path):
    from strategy_lab.platform import temp_cleanup

    root = tmp_path / "system-temp"
    root.mkdir()
    monkeypatch.setenv("TEMP", str(root))
    monkeypatch.setenv("TMP", str(root))
    monkeypatch.setenv("TMPDIR", str(root))
    monkeypatch.setattr(temp_cleanup, "system_temp_dir", lambda: root)


@pytest.fixture(scope="session")
def multi_results(tmp_path_factory):
    from results_multi import build_multi_project

    return build_multi_project(tmp_path_factory.mktemp("multi-results"))
