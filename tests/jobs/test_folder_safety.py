import shutil
from pathlib import Path

import pytest
from job_support import make_project, make_task

from results_support import TWO_ROUNDS, run_small_search

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.remove import delete_job
from strategy_lab.jobs.manage.results import export_search_results, search_results
from strategy_lab.jobs.state.folders import remove_pending_task_folders
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.database import open_database
from strategy_lab.storage.queue.tasks import (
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


def make_folder(root, relative):
    folder = root / relative
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "keep.txt").write_text("keep", encoding="utf-8")
    return folder


def pending_rows(project):
    with open_database(project.data_path) as connection:
        return connection.execute(
            "SELECT task_id, result_folder FROM pending_task_folders ORDER BY task_id"
        ).fetchall()


def insert_pending(project, task_id, result_folder):
    with open_database(project.data_path) as connection:
        connection.execute(
            "INSERT OR REPLACE INTO pending_task_folders (task_id, result_folder) "
            "VALUES (?, ?)",
            (task_id, result_folder),
        )


def test_delete_removes_new_folder_and_clears_pending(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    task = make_task(project)
    relative = canonical(task.id)
    folder = make_folder(project.data_path, relative)
    update_task(project.data_path, task.id, result_folder=relative)
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is True
    assert not folder.exists()
    assert pending_rows(project) == []


@pytest.mark.parametrize(
    "shape",
    [
        "tasks/{id}",
        "../outside",
        "searches/alpha/channel_breakout/{id}_2026-12-24",
        "searches/alpha/channel_breakout/{padded5}_2026-12-24",
        "searches/alpha/channel_breakout/{other:04d}_2026-12-24",
        "searches/alpha/channel_breakout/{id:04d}_2026-13-01",
        "searches/alpha/channel_breakout/{id:04d}_2026-12-24/x",
        "searches\\alpha\\channel_breakout\\{id:04d}_2026-12-24",
        "searches/alpha/channel_breakout/{id:04d}_2026-12-24/",
    ],
)
def test_delete_refuses_other_folder_shapes(tmp_path, shape):
    project = make_project(tmp_path, candles=False, marker=False)
    task = make_task(project)
    other = make_task(project)
    value = shape.format(
        id=task.id,
        other=other.id,
        padded5=f"{task.id:05d}",
    )
    old = make_folder(project.data_path, f"tasks/{task.id}")
    other_folder = make_folder(project.data_path, canonical(other.id))
    update_task(project.data_path, task.id, result_folder=value)
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is False
    assert old.exists()
    assert other_folder.exists()
    assert (old / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert pending_rows(project) == [(task.id, value)]


def test_delete_refuses_absolute_path(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    task = make_task(project)
    outside = make_folder(tmp_path, "outside")
    update_task(project.data_path, task.id, result_folder=str(outside))
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is False
    assert outside.exists()


@pytest.mark.parametrize(
    ("level", "removed"),
    [
        ("searches", False),
        ("instrument", False),
        ("strategy", False),
        ("task_folder", True),
        ("timeframe", True),
    ],
)
def test_delete_never_follows_junction_at_any_level(
    tmp_path, make_link, level, removed
):
    project = make_project(tmp_path, candles=False, marker=False)
    task = make_task(project)
    relative = canonical(task.id)
    outside = tmp_path / "outside"
    outside.mkdir()
    keep = outside / "keep.txt"
    keep.write_text("keep", encoding="utf-8")
    parts = relative.split("/")
    if level == "searches":
        rest = outside.joinpath(*parts[1:])
        rest.mkdir(parents=True)
        (rest / "inside.txt").write_text("inside", encoding="utf-8")
        make_link(project.data_path / parts[0], outside)
        safe_file = rest / "inside.txt"
    elif level == "instrument":
        rest = outside.joinpath(*parts[2:])
        rest.mkdir(parents=True)
        (rest / "inside.txt").write_text("inside", encoding="utf-8")
        (project.data_path / parts[0]).mkdir(parents=True)
        make_link(project.data_path / parts[0] / parts[1], outside)
        safe_file = rest / "inside.txt"
    elif level == "strategy":
        rest = outside.joinpath(*parts[3:])
        rest.mkdir(parents=True)
        (rest / "inside.txt").write_text("inside", encoding="utf-8")
        (project.data_path / parts[0] / parts[1]).mkdir(parents=True)
        make_link(project.data_path / parts[0] / parts[1] / parts[2], outside)
        safe_file = rest / "inside.txt"
    elif level == "task_folder":
        (project.data_path / parts[0] / parts[1] / parts[2]).mkdir(parents=True)
        make_link(
            project.data_path / parts[0] / parts[1] / parts[2] / parts[3], outside
        )
        safe_file = keep
    else:
        folder = project.data_path / relative
        folder.mkdir(parents=True)
        make_link(folder / "M1", outside)
        safe_file = keep
    update_task(project.data_path, task.id, result_folder=relative)
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is removed
    assert keep.exists()
    assert safe_file.exists()
    assert safe_file.read_text(encoding="utf-8") in ("keep", "inside")


def test_sweep_uses_recorded_path_and_clears_after_removal(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    relative = canonical(9)
    folder = make_folder(project.data_path, relative)
    other = make_folder(project.data_path, canonical(10))
    insert_pending(project, 9, relative)
    removed = remove_pending_task_folders(project.data_path)
    assert removed == (folder,)
    assert not folder.exists()
    assert other.exists()
    assert pending_rows(project) == []


def test_sweep_keeps_null_and_refused_records_and_other_deletes_work(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    old = make_folder(project.data_path, "tasks/1")
    outside = make_folder(tmp_path, "outside")
    insert_pending(project, 1, None)
    insert_pending(project, 2, None)
    insert_pending(project, 2, "tasks/2")
    insert_pending(project, 3, str(outside))
    insert_pending(project, 4, canonical(5))
    insert_pending(project, 5, "searches/alpha/channel_breakout/4_2026-12-24")
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"] == []
    assert old.exists()
    assert outside.exists()
    assert pending_rows(project) == [
        (1, None),
        (2, "tasks/2"),
        (3, str(outside)),
        (4, canonical(5)),
        (5, "searches/alpha/channel_breakout/4_2026-12-24"),
    ]
    task = make_task(project)
    deleted = delete_job(project.root, task.id)
    assert deleted["deleted"] is True
    assert old.exists()
    assert outside.exists()


def test_sweep_leaves_parent_junction_and_record(tmp_path, make_link):
    project = make_project(tmp_path, candles=False, marker=False)
    outside = tmp_path / "outside"
    target = outside / "channel_breakout" / "0001_2026-12-24"
    target.mkdir(parents=True)
    keep = target / "keep.txt"
    keep.write_text("keep", encoding="utf-8")
    (project.data_path / "searches").mkdir()
    make_link(project.data_path / "searches" / "alpha", outside)
    relative = canonical(1)
    insert_pending(project, 1, relative)
    assert remove_pending_task_folders(project.data_path) == ()
    assert keep.exists()
    assert pending_rows(project) == [(1, relative)]


def test_locked_delete_leaves_record_for_later_sweep(tmp_path, monkeypatch):
    from strategy_lab.jobs.state import folders

    project = make_project(tmp_path, candles=False, marker=False)
    task = make_task(project)
    relative = canonical(task.id)
    folder = make_folder(project.data_path, relative)
    update_task(project.data_path, task.id, result_folder=relative)
    original = folders.remove_path

    def fail(path):
        raise OSError("locked")

    monkeypatch.setattr(folders, "remove_path", fail)
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is False
    assert folder.exists()
    assert pending_rows(project) == [(task.id, relative)]
    monkeypatch.setattr(folders, "remove_path", original)
    assert remove_pending_task_folders(project.data_path) == (folder,)
    assert not folder.exists()
    assert pending_rows(project) == []


def test_old_path_row_never_reads_writes_or_deletes_old_layout(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    current = get_task(project.data_path, task.id)
    new_folder = project.data_path / current.result_folder
    old_folder = project.data_path / f"tasks/{task.id}"
    shutil.copytree(new_folder, old_folder)
    update_task(
        project.data_path,
        task.id,
        result_folder=f"tasks/{task.id}",
    )
    with pytest.raises(SlabError) as info:
        search_results(project.root, task.id)
    assert info.value.code == "round_file_not_found"
    target = tmp_path / "out.csv"
    with pytest.raises(SlabError) as info:
        export_search_results(project.root, task.id, target)
    assert info.value.code == "round_file_not_found"
    assert not target.exists()
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is False
    assert old_folder.exists()
    assert get_task(project.data_path, task.id) is None
    assert pending_rows(project) == [(task.id, f"tasks/{task.id}")]
    run_worker(project.root, stream=Quiet(), signature="sig")
    assert old_folder.exists()
    assert pending_rows(project) == [(task.id, f"tasks/{task.id}")]
