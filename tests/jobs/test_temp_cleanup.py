import os
import time

import pytest
from job_support import make_project

from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.platform import temp_cleanup


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def age_tree(path, when):
    paths = [path]
    if path.is_dir() and not path.is_symlink():
        paths.extend(path.rglob("*"))
    for item in sorted(paths, key=lambda value: len(str(value)), reverse=True):
        if item.is_symlink():
            continue
        os.utime(item, (when, when))


def test_remove_stale_duckdb_folders_rules(tmp_path, make_link):
    root = tmp_path / "temp-root"
    root.mkdir()
    now = 1_800_000_000.0
    old = now - (7 * 24 + 1) * 3600
    recent = now - (7 * 24 - 1) * 3600
    old_dir = root / "slab-duckdb-old"
    old_dir.mkdir()
    (old_dir / "data.tmp").write_text("old", encoding="utf-8")
    age_tree(old_dir, old)
    recent_dir = root / "slab-duckdb-recent"
    recent_dir.mkdir()
    (recent_dir / "data.tmp").write_text("recent", encoding="utf-8")
    age_tree(recent_dir, recent)
    other_prefix = root / "other-prefix-old"
    other_prefix.mkdir()
    age_tree(other_prefix, old)
    plain_file = root / "slab-duckdb-file"
    plain_file.write_text("plain", encoding="utf-8")
    os.utime(plain_file, (old, old))
    mixed = root / "slab-duckdb-mixed"
    mixed.mkdir()
    mixed_child = mixed / "recent.tmp"
    mixed_child.write_text("recent", encoding="utf-8")
    age_tree(mixed, old)
    os.utime(mixed_child, (recent, recent))
    os.utime(mixed, (old, old))
    nested = root / "nested"
    nested.mkdir()
    nested_old = nested / "slab-duckdb-nested"
    nested_old.mkdir()
    age_tree(nested_old, old)
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / "keep.txt"
    outside_file.write_text("keep", encoding="utf-8")
    os.utime(outside_file, (old, old))
    os.utime(outside, (old, old))
    link_dir = root / "slab-duckdb-link"
    make_link(link_dir, outside)
    inside_link_dir = root / "slab-duckdb-with-link"
    inside_link_dir.mkdir()
    make_link(inside_link_dir / "escape", outside)
    age_tree(inside_link_dir, old)
    removed = temp_cleanup.remove_stale_duckdb_folders(root, now=now)
    assert old_dir in removed
    assert not old_dir.exists()
    assert inside_link_dir in removed
    assert not inside_link_dir.exists()
    assert outside_file.read_text(encoding="utf-8") == "keep"
    assert outside.exists()
    assert recent_dir.exists()
    assert other_prefix.exists()
    assert plain_file.exists()
    assert mixed.exists()
    assert mixed_child.exists()
    assert nested_old.exists()
    assert link_dir.exists()


def test_remove_stale_duckdb_folders_ignores_failures(tmp_path, monkeypatch):
    root = tmp_path / "temp"
    root.mkdir()
    now = 1_800_000_000.0
    old_time = now - (7 * 24 + 2) * 3600
    first = root / "slab-duckdb-fail"
    second = root / "slab-duckdb-ok"
    first.mkdir()
    second.mkdir()
    age_tree(first, old_time)
    age_tree(second, old_time)
    original = temp_cleanup.remove_path

    def fail(path):
        raise OSError("locked")

    monkeypatch.setattr(temp_cleanup, "remove_path", fail)
    removed = temp_cleanup.remove_stale_duckdb_folders(root, now=now)
    assert removed == ()
    assert first.exists() and second.exists()
    monkeypatch.setattr(temp_cleanup, "remove_path", original)
    removed = temp_cleanup.remove_stale_duckdb_folders(root, now=now)
    assert set(removed) == {first, second}
    assert not first.exists() and not second.exists()


def test_worker_startup_removes_only_old_duckdb_folders(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False, name="worker")
    temp_root = tmp_path / "worker-temp"
    temp_root.mkdir()
    now = time.time()
    old_dir = temp_root / "slab-duckdb-old"
    old_dir.mkdir()
    age_tree(old_dir, now - (7 * 24 + 1) * 3600)
    recent_dir = temp_root / "slab-duckdb-recent"
    recent_dir.mkdir()
    age_tree(recent_dir, now - (7 * 24 - 1) * 3600)
    monkeypatch.setattr(temp_cleanup, "system_temp_dir", lambda: temp_root)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"] == []
    assert not old_dir.exists()
    assert recent_dir.exists()
