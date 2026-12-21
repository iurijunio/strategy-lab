import errno
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

import strategy_lab.importing.importer as importer_module
import strategy_lab.importing.source as source_module
from strategy_lab.errors import SlabError
from strategy_lab.importing import import_candles
from strategy_lab.storage.candle_reader import read_all_candles_without_cut
from strategy_lab.storage.catalog import list_entries

HOLDER = (
    "import sys, time\n"
    "from pathlib import Path\n"
    "from strategy_lab.platform.file_lock import file_lock\n"
    "lock = Path(sys.argv[1])\n"
    "ready = Path(sys.argv[2])\n"
    "with file_lock(lock):\n"
    "    ready.write_text('ready', encoding='utf-8')\n"
    "    time.sleep(60)\n"
)


def base_now():
    return datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def baseline(instrument, source, data_path):
    row = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    source.write(instrument, 2026, [row])
    return import_candles(data_path, source.root, "alpha", instrument, now=base_now())


def test_damaged_stored_candles_refused_before_writing(instrument, source, data_path):
    baseline(instrument, source, data_path)
    entry = list_entries(data_path, "alpha")[0]
    added = source.row(datetime(2026, 12, 19, 9, 0), volume=2)
    original = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    source.write(instrument, 2026, [original, added])
    source_before = source.hashes(instrument)
    (data_path / entry.relative_path).write_bytes(b"damaged")
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert caught.value.code == "candles_corrupted"
    assert caught.value.file == entry.relative_path
    assert list_entries(data_path, "alpha") == [entry]
    assert not (data_path / "candles/alpha/2026-12/v2.parquet").exists()
    assert source.hashes(instrument) == source_before


def test_source_change_during_copy_is_busy(
    instrument, source, data_path, file_hashes, monkeypatch
):
    baseline(instrument, source, data_path)
    entries_before = list_entries(data_path, "alpha")
    candles_before = file_hashes(data_path / "candles")
    added = source.row(datetime(2026, 12, 19, 9, 0), volume=2)
    original_row = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    source.write(instrument, 2026, [original_row, added])
    original_copy = source_module.copy_file

    def tamper(src, dst):
        original_copy(src, dst)
        with open(src, "ab") as handle:
            handle.write(b"changed")

    monkeypatch.setattr(source_module, "copy_file", tamper)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert caught.value.code == "source_busy"
    assert list_entries(data_path, "alpha") == entries_before
    assert file_hashes(data_path / "candles") == candles_before
    assert list(data_path.glob(".import-tmp-*")) == []


def test_novo_folder_during_copy_is_busy(
    instrument, source, data_path, file_hashes, monkeypatch
):
    baseline(instrument, source, data_path)
    entries_before = list_entries(data_path, "alpha")
    candles_before = file_hashes(data_path / "candles")
    added = source.row(datetime(2026, 12, 19, 9, 0), volume=2)
    original_row = source.row(datetime(2026, 12, 18, 9, 0), volume=1)
    source.write(instrument, 2026, [original_row, added])
    original_copy = source_module.copy_file

    def add_sibling(src, dst):
        original_copy(src, dst)
        (source.root / f"{instrument.source_folder}.novo").mkdir(parents=True)

    monkeypatch.setattr(source_module, "copy_file", add_sibling)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert caught.value.code == "source_busy"
    assert list_entries(data_path, "alpha") == entries_before
    assert file_hashes(data_path / "candles") == candles_before
    assert list(data_path.glob(".import-tmp-*")) == []


def test_locked_source_file_during_copy_is_busy(
    instrument, source, data_path, monkeypatch
):
    baseline(instrument, source, data_path)

    def locked(src, dst):
        raise PermissionError("locked")

    monkeypatch.setattr(source_module, "copy_file", locked)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert caught.value.code == "source_busy"
    assert list(data_path.glob(".import-tmp-*")) == []


def test_crash_before_catalog_swap_keeps_old_and_next_cleans(
    instrument, source, data_path, monkeypatch
):
    baseline(instrument, source, data_path)
    corrected = source.row(datetime(2026, 12, 18, 9, 0), volume=5)
    source.write(instrument, 2026, [corrected])

    def crash(*args, **kwargs):
        raise RuntimeError("crash")

    with monkeypatch.context() as context:
        context.setattr(importer_module, "replace_months", crash)
        with pytest.raises(RuntimeError):
            import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    crash_file = data_path / "candles/alpha/2026-12/v2.parquet"
    assert crash_file.is_file()
    assert list_entries(data_path, "alpha")[0].version == 1
    old = read_all_candles_without_cut(data_path, "alpha")
    assert old.volume.tolist() == [1]
    stray = data_path / ".import-tmp-crashed"
    stray.mkdir()
    (stray / "part").write_bytes(b"x")
    result = import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert result.corrected == 1
    assert result.months_written == ("2026-12",)
    assert list_entries(data_path, "alpha")[0].version == 2
    assert read_all_candles_without_cut(data_path, "alpha").volume.tolist() == [5]
    assert not stray.exists()
    versions = list((data_path / "candles/alpha/2026-12").glob("*.parquet"))
    assert [path.name for path in versions] == ["v2.parquet"]


def test_late_device_clock_never_drops_stored_candles(instrument, source, data_path):
    rows = [
        source.row(datetime(2026, 12, 10, 9, 0), volume=1),
        source.row(datetime(2026, 12, 18, 9, 0), volume=2),
    ]
    source.write(instrument, 2026, rows)
    import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    rows[0] = source.row(datetime(2026, 12, 10, 9, 0), volume=7)
    rows.append(source.row(datetime(2026, 12, 19, 9, 0), volume=3))
    source.write(instrument, 2026, rows)
    late = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
    result = import_candles(data_path, source.root, "alpha", instrument, now=late)
    assert result.corrected == 1
    assert result.added == 0
    assert read_all_candles_without_cut(data_path, "alpha").volume.tolist() == [7, 2]


def test_refused_source_keeps_files_outside_the_catalog(instrument, source, data_path):
    orphan = data_path / "candles/alpha/2026-11/v1.parquet"
    orphan.parent.mkdir(parents=True)
    orphan.write_bytes(b"orphan")
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert caught.value.code == "source_not_found"
    assert orphan.exists()
    baseline(instrument, source, data_path)
    assert not orphan.exists()


def test_full_disk_during_copy_is_not_reported_as_busy(
    instrument, source, data_path, monkeypatch
):
    baseline(instrument, source, data_path)

    def full(src, dst):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(source_module, "copy_file", full)
    with pytest.raises(SlabError) as caught:
        import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert caught.value.code == "internal_error"
    assert "space" in caught.value.hint
    assert list(data_path.glob(".import-tmp-*")) == []


def test_old_file_delete_failure_after_swap_does_not_fail(
    instrument, source, data_path, monkeypatch
):
    baseline(instrument, source, data_path)
    corrected = source.row(datetime(2026, 12, 18, 9, 0), volume=5)
    source.write(instrument, 2026, [corrected])
    original_unlink = Path.unlink

    def deny_old(self, *args, **kwargs):
        if self.name == "v1.parquet":
            raise PermissionError("busy")
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", deny_old)
    result = import_candles(data_path, source.root, "alpha", instrument, now=base_now())
    assert result.corrected == 1
    assert list_entries(data_path, "alpha")[0].version == 2
    assert (data_path / "candles/alpha/2026-12/v1.parquet").exists()


def test_concurrent_import_is_refused(instrument, source, data_path):
    lock = data_path / "import.lock"
    ready = data_path / "ready"
    process = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(lock), str(ready)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 10
        while not ready.exists():
            assert process.poll() is None
            assert time.monotonic() < deadline
            time.sleep(0.02)
        with pytest.raises(SlabError) as caught:
            import_candles(data_path, source.root, "alpha", instrument, now=base_now())
        assert caught.value.code == "import_running"
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        if process.stderr is not None and not process.stderr.closed:
            process.stderr.close()
