import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from job_support import make_project, make_task, result_folder

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.remove import delete_job
from strategy_lab.jobs.state.folders import remove_pending_task_folders
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.tasks import (
    create_task,
    delete_task_unless_running,
    get_task,
    pending_folder_task_ids,
    update_task,
)


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def canonical(task_id, day="2026-12-24"):
    return f"searches/alpha/channel_breakout/{task_id:04d}_{day}"


def make_folder(project, task_id=1, relative=None):
    relative = canonical(task_id) if relative is None else relative
    folder = project.data_path / relative
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "keep.parquet").write_text("keep", encoding="utf-8")
    return folder


def insert_pending(project, task_id, relative):
    with open_database(project.data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                "INSERT OR REPLACE INTO pending_task_folders "
                "(task_id, result_folder) VALUES (?, ?)",
                (task_id, relative),
            )


def test_missing_empty_and_new_database_keep_folders(tmp_path):
    missing = make_project(tmp_path, candles=False, marker=False, name="missing")
    folder = make_folder(missing, 1, canonical(1))
    assert not (missing.data_path / "slab.db").exists()
    with pytest.raises(SlabError) as info:
        delete_job(missing.root, 999)
    assert info.value.code == "task_not_found"
    assert folder.exists()
    answer = run_worker(missing.root, stream=Quiet(), signature="sig")
    assert answer["tasks"] == []
    assert folder.exists()

    empty = make_project(tmp_path, candles=False, marker=False, name="empty")
    (empty.data_path / "slab.db").write_bytes(b"")
    empty_folder = make_folder(empty, 1, canonical(1))
    with pytest.raises(SlabError) as info:
        delete_job(empty.root, 999)
    assert info.value.code == "task_not_found"
    assert empty_folder.exists()
    run_worker(empty.root, stream=Quiet(), signature="sig")
    assert empty_folder.exists()

    recreated = make_project(tmp_path, candles=False, marker=False, name="recreated")
    with open_database(recreated.data_path):
        pass
    recreated_folder = make_folder(recreated, 1, canonical(1))
    run_worker(recreated.root, stream=Quiet(), signature="sig")
    assert recreated_folder.exists()
    with pytest.raises(SlabError) as info:
        delete_job(recreated.root, 999)
    assert info.value.code == "task_not_found"
    assert recreated_folder.exists()


def test_corrupt_database_keeps_folders(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False, name="corrupt")
    folder = make_folder(project, 1, canonical(1))
    (project.data_path / "slab.db").write_bytes(b"not a sqlite database" * 100)
    with pytest.raises(SlabError) as info:
        delete_job(project.root, 999)
    assert info.value.code == "schema_invalid"
    assert folder.exists()
    with pytest.raises(SlabError) as info:
        run_worker(project.root, stream=Quiet(), signature="sig")
    assert info.value.code == "schema_invalid"
    assert folder.exists()


def test_plain_file_and_unicode_numeric_folders_are_kept(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False, name="plain")
    parent = project.data_path / "searches" / "alpha" / "channel_breakout"
    parent.mkdir(parents=True)
    (parent / "0001_2026-12-24").write_text("not a folder", encoding="utf-8")
    for name in ("Ù Ù Ù Ù¡_2026-12-24", "0001_Ù¢Ù Ù¢Ù¦-Ù¡Ù¢-Ù¢Ù¤"):
        folder = parent / name
        folder.mkdir()
        (folder / "keep.txt").write_text("keep", encoding="utf-8")
    run_worker(project.root, stream=Quiet(), signature="sig")
    for name in ("0001_2026-12-24", "Ù Ù Ù Ù¡_2026-12-24", "0001_Ù¢Ù Ù¢Ù¦-Ù¡Ù¢-Ù¢Ù¤"):
        assert (parent / name).exists()
    assert (parent / "Ù Ù Ù Ù¡_2026-12-24" / "keep.txt").read_text(
        encoding="utf-8"
    ) == "keep"
    with pytest.raises(SlabError) as info:
        delete_job(project.root, 999)
    assert info.value.code == "task_not_found"

    other = make_project(tmp_path, candles=False, marker=False, name="plain_task")
    task = make_task(other)
    relative = canonical(task.id)
    target = other.data_path / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("plain", encoding="utf-8")
    update_task(other.data_path, task.id, result_folder=relative)
    answer = delete_job(other.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is False
    assert target.read_text(encoding="utf-8") == "plain"
    run_worker(other.root, stream=Quiet(), signature="sig")
    assert target.read_text(encoding="utf-8") == "plain"


def test_only_pending_folders_are_swept_at_worker_start(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False, name="pending")
    pending_id = 41
    kept_id = 42
    relative = canonical(pending_id)
    pending = make_folder(project, pending_id, relative)
    kept = make_folder(project, kept_id, canonical(kept_id))
    insert_pending(project, pending_id, relative)
    removed = remove_pending_task_folders(project.data_path)
    assert removed == (pending,)
    assert not pending.exists()
    assert kept.exists()
    assert pending_folder_task_ids(project.data_path) == []

    other = make_project(tmp_path, candles=False, marker=False, name="worker_pending")
    worker_pending = make_folder(other, pending_id, relative)
    worker_kept = make_folder(other, kept_id, canonical(kept_id))
    insert_pending(other, pending_id, relative)
    answer = run_worker(other.root, stream=Quiet(), signature="sig")
    assert answer["tasks"] == []
    assert not worker_pending.exists()
    assert worker_kept.exists()


def test_killed_process_between_row_delete_and_folder_remove_is_swept_later(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False, name="killed")
    task = make_task(project)
    relative = canonical(task.id)
    folder = make_folder(project, task.id, relative)
    update_task(project.data_path, task.id, result_folder=relative)
    script = tmp_path / "delete_row_then_die.py"
    script.write_text(
        "import os, sys\n"
        "from pathlib import Path\n"
        "from strategy_lab.storage.queue.tasks import delete_task_unless_running\n"
        "result = delete_task_unless_running(Path(sys.argv[1]), int(sys.argv[2]))\n"
        "os._exit(9 if result == 'deleted' else 8)\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, str(script), str(project.data_path), str(task.id)],
        cwd=Path(__file__).resolve().parents[2],
        timeout=60,
    )
    assert result.returncode == 9
    assert get_task(project.data_path, task.id) is None
    assert pending_folder_task_ids(project.data_path) == [task.id]
    assert folder.exists()
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"] == []
    assert not folder.exists()
    assert pending_folder_task_ids(project.data_path) == []


def test_locked_delete_folder_is_swept_later(tmp_path, monkeypatch):
    from strategy_lab.jobs.state import folders

    project = make_project(tmp_path, candles=False, marker=False, name="locked")
    task = make_task(project)
    relative = canonical(task.id)
    folder = make_folder(project, task.id, relative)
    update_task(project.data_path, task.id, result_folder=relative)
    original = folders.remove_path

    def fail(path):
        raise OSError("locked")

    monkeypatch.setattr(folders, "remove_path", fail)
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is False
    assert folder.exists()
    assert pending_folder_task_ids(project.data_path) == [task.id]
    monkeypatch.setattr(folders, "remove_path", original)
    second = create_task(project.data_path, "search", "channel_breakout", "alpha")
    delete_job(project.root, second.id)
    assert not folder.exists()
    assert pending_folder_task_ids(project.data_path) == []


def test_schema_validation_includes_pending_folder_table(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False, name="schema")
    with open_database(project.data_path):
        pass
    connection = sqlite3.connect(project.data_path / "slab.db")
    try:
        connection.execute("DROP TABLE pending_task_folders")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(SlabError) as info:
        with open_database(project.data_path):
            pass
    assert info.value.code == "schema_invalid"
    assert "pending_task_folders" in info.value.message


def test_delete_never_started_task_keeps_old_folder(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False, name="never_started")
    folder = project.data_path / "tasks" / "1"
    folder.mkdir(parents=True)
    (folder / "keep.parquet").write_text("keep", encoding="utf-8")
    task = create_task(project.data_path, "search", "channel_breakout", "alpha")
    assert task.id == 1 and task.result_folder is None
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert get_task(project.data_path, task.id) is None
    assert folder.exists()
    assert (folder / "keep.parquet").exists()
    assert pending_folder_task_ids(project.data_path) == []


def test_delete_task_with_result_folder_but_missing_folder_clears_record(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False, name="missing_folder")
    task = make_task(project)
    relative = canonical(task.id)
    update_task(project.data_path, task.id, result_folder=relative)
    assert not (project.data_path / relative).exists()
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is True
    assert pending_folder_task_ids(project.data_path) == []


def test_prepare_sets_result_folder_before_creating_folder(tmp_path, monkeypatch):
    from strategy_lab.jobs.prepare.setup import prepare_task

    project = make_project(tmp_path, name="order")
    task = make_task(project)
    target = project.data_path / result_folder(project, task.id)
    original_mkdir = Path.mkdir

    def fail_mkdir(self, *args, **kwargs):
        if self == target:
            raise OSError("crash after recording result_folder")
        return original_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", fail_mkdir)
    with pytest.raises(OSError):
        prepare_task(project.root, project.data_path, task.id, "sig")
    assert get_task(project.data_path, task.id).result_folder == result_folder(
        project, task.id
    )
    assert not target.exists()
    monkeypatch.setattr(Path, "mkdir", original_mkdir)
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is True
    assert pending_folder_task_ids(project.data_path) == []
