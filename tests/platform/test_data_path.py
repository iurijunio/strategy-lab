from pathlib import Path, PurePosixPath

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.platform import data_path
from strategy_lab.platform.data_path import (
    is_blocked_linux_path,
    prepare_data_path,
    resolve_data_path,
)


@pytest.mark.parametrize(
    "path",
    [
        PurePosixPath("/sdcard"),
        PurePosixPath("/sdcard/data"),
        PurePosixPath("/sdcard/a/b"),
        PurePosixPath("/storage"),
        PurePosixPath("/storage/data"),
        PurePosixPath("/storage/emulated/0/data"),
    ],
)
def test_blocked_linux_prefixes(path):
    assert is_blocked_linux_path(path) is True


@pytest.mark.parametrize(
    "path",
    [
        PurePosixPath("/storage2"),
        PurePosixPath("/storage2/data"),
        PurePosixPath("/home/x/storage"),
        PurePosixPath("/home/x/storage/data"),
        PurePosixPath("/data"),
        PurePosixPath("/sdcardx/data"),
        PurePosixPath("storage/data"),
        PurePosixPath("sdcard/data"),
    ],
)
def test_similar_linux_paths_not_blocked(path):
    assert is_blocked_linux_path(path) is False


def test_resolve_relative_starts_at_root(tmp_path):
    assert resolve_data_path(tmp_path, "data") == tmp_path / "data"
    assert resolve_data_path(tmp_path, "nested/data") == tmp_path / "nested" / "data"


def test_resolve_absolute_kept(tmp_path):
    absolute = tmp_path / "custom"
    assert resolve_data_path(tmp_path, str(absolute)) == absolute
    assert resolve_data_path(tmp_path, absolute) == absolute


def test_prepare_creates_missing_folder(tmp_path):
    target = tmp_path / "data"
    result = prepare_data_path(target, system="win32")
    assert result == target
    assert target.is_dir()


def test_prepare_creates_nested_folder(tmp_path):
    target = tmp_path / "a" / "b" / "data"
    prepare_data_path(target, system="linux")
    assert target.is_dir()


def test_prepare_accepts_existing_folder(tmp_path):
    target = tmp_path / "data"
    target.mkdir()
    (target / "keep.txt").write_text("x", encoding="utf-8")
    prepare_data_path(target, system="win32")
    assert [p.name for p in target.iterdir()] == ["keep.txt"]
    assert (target / "keep.txt").read_text(encoding="utf-8") == "x"


def test_prepare_rejects_unwritable_existing_folder(tmp_path, monkeypatch):
    target = tmp_path / "data"
    target.mkdir()

    def deny(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(data_path.tempfile, "TemporaryFile", deny)
    with pytest.raises(SlabError) as exc_info:
        prepare_data_path(target, system="win32")
    assert exc_info.value.code == "data_path_unusable"
    assert list(target.iterdir()) == []


def test_prepare_linux_rejects_symlink_resolved_to_storage(tmp_path, monkeypatch):
    def fake_resolve(self, *args, **kwargs):
        return Path("/storage/real")

    monkeypatch.setattr(Path, "resolve", fake_resolve)
    target = tmp_path / "data"
    with pytest.raises(SlabError) as exc_info:
        prepare_data_path(target, system="linux")
    assert exc_info.value.code == "data_path_unusable"
    assert not target.exists()


def test_prepare_rejects_file_in_place(tmp_path):
    target = tmp_path / "data"
    target.write_text("not a folder", encoding="utf-8")
    with pytest.raises(SlabError) as exc_info:
        prepare_data_path(target, system="win32")
    assert exc_info.value.code == "data_path_unusable"
    assert target.is_file()
    assert target.read_text(encoding="utf-8") == "not a folder"


def test_prepare_rejects_file_as_parent(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("file", encoding="utf-8")
    with pytest.raises(SlabError) as exc_info:
        prepare_data_path(blocker / "data", system="win32")
    assert exc_info.value.code == "data_path_unusable"


def test_prepare_wraps_permission_error(tmp_path, monkeypatch):
    target = tmp_path / "data"

    def deny(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "mkdir", deny)
    with pytest.raises(SlabError) as exc_info:
        prepare_data_path(target, system="win32")
    assert exc_info.value.code == "data_path_unusable"


def test_prepare_linux_rejects_sdcard(tmp_path):
    target = Path("/sdcard/data")
    with pytest.raises(SlabError) as exc_info:
        prepare_data_path(target, system="linux")
    assert exc_info.value.code == "data_path_unusable"


@pytest.mark.parametrize("system", ["linux", "win32"])
def test_prepare_rejects_null_character(tmp_path, system):
    with pytest.raises(SlabError) as exc_info:
        prepare_data_path(tmp_path / "bad\0name", system=system)
    assert exc_info.value.code == "data_path_unusable"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("path", ["/sdcard/data", "/storage/emulated/0", "/bad\0name"])
def test_check_refuses_blocked_linux_paths(path):
    with pytest.raises(SlabError) as exc_info:
        data_path.check_data_path(Path(path), system="linux")
    assert exc_info.value.code == "data_path_unusable"


def test_check_creates_nothing(tmp_path):
    target = tmp_path / "data"
    for system in ("linux", "win32"):
        assert data_path.check_data_path(target, system=system) == target
    assert list(tmp_path.iterdir()) == []


def test_prepare_linux_rejects_storage(tmp_path):
    target = Path("/storage/emulated/0/data")
    with pytest.raises(SlabError) as exc_info:
        prepare_data_path(target, system="linux")
    assert exc_info.value.code == "data_path_unusable"


def test_prepare_linux_rejects_dotdot_to_storage(tmp_path):
    target = Path("/home/user/../../storage/data")
    with pytest.raises(SlabError) as exc_info:
        prepare_data_path(target, system="linux")
    assert exc_info.value.code == "data_path_unusable"


def test_prepare_windows_allows_sdcard_like_path(tmp_path, monkeypatch):
    target = tmp_path / "storage" / "data"
    prepare_data_path(target, system="win32")
    assert target.is_dir()


def test_prepare_linux_allows_folder_named_storage(tmp_path):
    target = tmp_path / "storage" / "data"
    prepare_data_path(target, system="linux")
    assert target.is_dir()


def test_prepare_linux_allows_storage2(tmp_path):
    target = tmp_path / "storage2" / "data"
    prepare_data_path(target, system="linux")
    assert target.is_dir()
