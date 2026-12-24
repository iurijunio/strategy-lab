import shutil

from job_support import make_project, make_task, result_folder
from manage_support import error_code, subprocess_lock

from strategy_lab.jobs.manage.remove import delete_job
from strategy_lab.jobs.state.worker_lock import recover_before_command
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.queue.attempts import list_attempts


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def canonical(task_id, day="2026-12-24"):
    return f"searches/alpha/channel_breakout/{task_id:04d}_{day}"


def test_delete_removes_task_pins_and_folder_but_attempts_stay(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    assert list_attempts(project.data_path)
    folder = project.data_path / result_folder(project, task.id)
    assert folder.is_dir()
    deleted = delete_job(project.root, task.id)
    assert deleted["status"] == "ok"
    assert deleted["deleted"] is True
    assert deleted["folder_removed"] is True
    assert not folder.exists()
    assert len(list_attempts(project.data_path)) == 1
    error = error_code(delete_job, project.root, task.id)
    assert error.code == "task_not_found"


def test_delete_refuses_running_in_the_delete_statement(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    from strategy_lab.storage.queue.tasks import change_state, get_task

    assert change_state(project.data_path, task.id, "queued", "running")
    lock_holder = subprocess_lock(tmp_path, project.data_path / "worker.lock")
    try:
        error = error_code(delete_job, project.root, task.id)
        assert error.code == "task_state_invalid"
        assert error.details["state"] == "running"
        assert get_task(project.data_path, task.id) is not None
    finally:
        lock_holder.terminate()
        lock_holder.wait(timeout=10)
    recovered, live = recover_before_command(project.data_path)
    assert (recovered, live) == ([task.id], False)
    deleted = delete_job(project.root, task.id)
    assert deleted["deleted"] is True
    assert get_task(project.data_path, task.id) is None


def test_delete_only_removes_folder_that_belongs_to_task(tmp_path, make_link):
    from strategy_lab.storage.queue.tasks import get_task, update_task

    project = make_project(tmp_path, candles=False, marker=False)
    outside = tmp_path / "outside"
    outside.mkdir()
    keep = outside / "keep.txt"
    keep.write_text("keep", encoding="utf-8")
    other = make_task(project)
    other_relative = canonical(other.id)
    other_folder = project.data_path / other_relative
    other_folder.mkdir(parents=True)
    (other_folder / "keep.txt").write_text("other", encoding="utf-8")
    for value in [
        "../outside",
        str(outside),
        other_relative,
        f"tasks/{outside.name}",
        f"{canonical(1)}/../../outside",
    ]:
        task = make_task(project)
        update_task(project.data_path, task.id, result_folder=value)
        answer = delete_job(project.root, task.id)
        assert answer["deleted"] is True
        assert answer["folder_removed"] is False
        assert get_task(project.data_path, task.id) is None
    assert keep.read_text(encoding="utf-8") == "keep"
    assert (other_folder / "keep.txt").read_text(encoding="utf-8") == "other"
    linked = make_task(project)
    relative = canonical(linked.id)
    link = project.data_path / relative
    link.parent.mkdir(parents=True, exist_ok=True)
    make_link(link, outside)
    update_task(project.data_path, linked.id, result_folder=relative)
    answer = delete_job(project.root, linked.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is True
    assert keep.read_text(encoding="utf-8") == "keep"
    assert not link.exists()
    parent_linked = make_task(project)
    searches = project.data_path / "searches"
    if searches.exists():
        shutil.rmtree(searches)
    make_link(searches, outside)
    update_task(
        project.data_path,
        parent_linked.id,
        result_folder=canonical(parent_linked.id),
    )
    answer = delete_job(project.root, parent_linked.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is False
    assert keep.read_text(encoding="utf-8") == "keep"


def test_locked_folder_delete_keeps_record_until_swept(tmp_path, monkeypatch):
    from strategy_lab.jobs.state import folders
    from strategy_lab.storage.queue.tasks import (
        get_task,
        pending_folder_task_ids,
        update_task,
    )

    project = make_project(tmp_path, candles=False, marker=False)
    first = make_task(project)
    relative = canonical(first.id)
    folder = project.data_path / relative
    folder.mkdir(parents=True)
    (folder / "file.parquet").write_text("x", encoding="utf-8")
    update_task(project.data_path, first.id, result_folder=relative)
    original = folders.remove_path

    def fail_once(path):
        raise OSError("locked")

    monkeypatch.setattr(folders, "remove_path", fail_once)
    answer = delete_job(project.root, first.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is False
    assert get_task(project.data_path, first.id) is None
    assert folder.exists()
    assert pending_folder_task_ids(project.data_path) == [first.id]
    monkeypatch.setattr(folders, "remove_path", original)
    second = make_task(project)
    delete_job(project.root, second.id)
    assert not folder.exists()
    assert not (project.data_path / canonical(second.id)).exists()
    assert pending_folder_task_ids(project.data_path) == []


def test_worker_startup_keeps_unrecorded_folder(tmp_path):
    project = make_project(tmp_path)
    orphan = project.data_path / canonical(999)
    orphan.mkdir(parents=True)
    (orphan / "file.parquet").write_text("x", encoding="utf-8")
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"] == []
    assert orphan.exists()
