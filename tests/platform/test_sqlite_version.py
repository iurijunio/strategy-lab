import sqlite3

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.platform.sqlite_version import (
    check_sqlite_version,
    is_supported_sqlite,
)


@pytest.mark.parametrize(
    "version",
    [
        (3, 50, 4),
        (3, 51, 2),
        (3, 50, 6),
        (3, 44, 5),
        (3, 45, 0),
        (3, 49, 9),
    ],
)
def test_unsupported_versions_refused(version):
    assert is_supported_sqlite(version) is False


@pytest.mark.parametrize(
    "version",
    [
        (3, 44, 6),
        (3, 50, 7),
        (3, 51, 3),
        (3, 52, 0),
        (3, 55, 0),
        (4, 0, 0),
    ],
)
def test_supported_versions_accepted(version):
    assert is_supported_sqlite(version) is True


def test_check_supported_returns_none():
    assert check_sqlite_version((3, 51, 3)) is None


def test_check_unsupported_raises_with_version_and_hint():
    with pytest.raises(SlabError) as exc_info:
        check_sqlite_version((3, 50, 4))
    error = exc_info.value
    assert error.code == "sqlite_unsupported"
    assert "3.50.4" in error.message
    assert "uv sync" in error.hint


def test_running_version_accepted_by_default():
    assert is_supported_sqlite(sqlite3.sqlite_version_info) is True
    check_sqlite_version()


def test_default_uses_running_version():
    with pytest.raises(SlabError) as exc_info:
        check_sqlite_version((3, 40, 0))
    assert "3.40.0" in exc_info.value.message
