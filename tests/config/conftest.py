import shutil

import pytest

from strategy_lab.config.paths import project_root


@pytest.fixture
def factory_root(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(
        project_root() / "configs" / "defaults",
        root / "configs" / "defaults",
    )
    return root
