import os
from datetime import datetime, timezone

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.importing import import_candles
from strategy_lab.importing.source import cleanup_temp_dirs
from strategy_lab.importing.storage import cleanup_untracked
from strategy_lab.storage.candles.catalog import list_entries

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def import_one(instrument, source, data_path, volume=1):
    row = source.row(datetime(2026, 12, 18, 9, 0), volume=volume)
    source.write(instrument, 2026, [row])
    return import_candles(data_path, source.root, "alpha", instrument, now=NOW)


@pytest.fixture
def outside(tmp_path):
    folder = tmp_path / "outside"
    folder.mkdir()
    (folder / "keep.txt").write_text("keep", encoding="utf-8")
    return folder


@pytest.mark.parametrize(
    "link",
    ["candles", "candles/alpha", "candles/alpha/2026-12", "candles/alpha/2026-11/deep"],
)
def test_import_refuses_links_inside_candles(
    instrument, source, data_path, outside, file_hashes, make_link, link
):
    path = data_path / link
    path.parent.mkdir(parents=True, exist_ok=True)
    make_link(path, outside)
    before = file_hashes(outside)
    with pytest.raises(SlabError) as caught:
        import_one(instrument, source, data_path)
    assert caught.value.code == "data_path_unusable"
    assert link in caught.value.message
    assert file_hashes(outside) == before
    assert list_entries(data_path, "alpha") == []


def test_cleanup_never_enters_links(data_path, outside, make_link):
    folder = data_path / "candles/alpha"
    folder.mkdir(parents=True)
    link = folder / "escape"
    make_link(link, outside)
    orphan = folder / "orphan.parquet"
    orphan.write_bytes(b"orphan")
    cleanup_untracked(data_path, "alpha", [])
    assert not orphan.exists()
    assert link.exists()
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_cleanup_temp_dirs_removes_links(data_path, outside, make_link):
    link = data_path / ".import-tmp-stray"
    make_link(link, outside)
    cleanup_temp_dirs(data_path)
    assert not os.path.lexists(link)
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_import_refuses_broken_link_below_instrument(
    instrument, source, data_path, tmp_path, make_link
):
    target = tmp_path / "gone"
    target.mkdir()
    link = data_path / "candles/alpha/2026-11/gone"
    link.parent.mkdir(parents=True)
    make_link(link, target)
    target.rmdir()
    with pytest.raises(SlabError) as caught:
        import_one(instrument, source, data_path)
    assert caught.value.code == "data_path_unusable"
    assert "candles/alpha/2026-11/gone" in caught.value.message
    assert list_entries(data_path, "alpha") == []


def test_hidden_leftovers_are_removed(instrument, source, data_path):
    import_one(instrument, source, data_path)
    hidden = data_path / "candles/alpha/2026-12/.v2.parquet.tmp"
    hidden.write_bytes(b"part")
    import_one(instrument, source, data_path)
    assert not hidden.exists()
    assert (data_path / "candles/alpha/2026-12/v1.parquet").is_file()
