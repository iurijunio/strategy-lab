import os
import subprocess

import pytest


def _make_link(link, target):
    if os.name == "nt":
        command = ["cmd", "/c", "mklink", "/J", str(link), str(target)]
        if subprocess.run(command, capture_output=True).returncode != 0:
            pytest.fail("directory links are not available")
        return
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.fail("directory links are not available")


@pytest.fixture
def make_link():
    return _make_link
