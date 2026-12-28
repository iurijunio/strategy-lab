from pathlib import Path

import pytest
from job_support import make_project, make_task

from strategy_lab.jobs.manage.remove import delete_job
from strategy_lab.jobs.state.folders import remove_pending_task_folders
from strategy_lab.mining.files import result_folder as result_folder_module
from strategy_lab.mining.files.result_folder import ensure_task_folder
from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.tasks import update_task


def canonical(task_id, day="2026-12-24"):
    return f"searches/alpha/channel_breakout/{task_id:04d}_{day}"


def make_folder(root, relative):
    folder = root / relative
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "keep.txt").write_text("keep", encoding="utf-8")
    return folder


def prepare_task_folder(project, relative=None):
    task = make_task(project)
    chosen = canonical(task.id) if relative is None else relative
    folder = make_folder(project.data_path, chosen)
    update_task(project.data_path, task.id, result_folder=chosen)
    return task, chosen, folder


def pending_rows(project):
    with open_database(project.data_path) as connection:
        return connection.execute(
            "SELECT task_id, result_folder FROM pending_task_folders ORDER BY task_id"
        ).fetchall()


def insert_pending(project, task_id, result_folder):
    with open_database(project.data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                "INSERT OR REPLACE INTO pending_task_folders (task_id, result_folder) "
                "VALUES (?, ?)",
                (task_id, result_folder),
            )


def test_delete_last_search_removes_empty_parent_folders(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    task, _, folder = prepare_task_folder(project)
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is True
    assert not folder.exists()
    assert not (project.data_path / "searches").exists()
    assert project.data_path.is_dir()


def test_delete_keeps_sibling_search_parent_folders(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    first, _, first_folder = prepare_task_folder(project)
    second, _, second_folder = prepare_task_folder(project)
    answer = delete_job(project.root, first.id)
    assert answer["folder_removed"] is True
    assert not first_folder.exists()
    assert second_folder.is_dir()
    assert (second_folder / "keep.txt").is_file()
    assert (project.data_path / "searches" / "alpha" / "channel_breakout").is_dir()


def test_delete_keeps_other_strategy_and_instrument_folders(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    task, _, folder = prepare_task_folder(project)
    other_strategy = make_task(project)
    strategy_relative = f"searches/alpha/other/{other_strategy.id:04d}_2026-12-24"
    strategy_folder = make_folder(project.data_path, strategy_relative)
    update_task(project.data_path, other_strategy.id, result_folder=strategy_relative)
    other_instrument = make_task(project)
    instrument_relative = (
        f"searches/beta/channel_breakout/{other_instrument.id:04d}_2026-12-24"
    )
    instrument_folder = make_folder(project.data_path, instrument_relative)
    update_task(
        project.data_path, other_instrument.id, result_folder=instrument_relative
    )
    answer = delete_job(project.root, task.id)
    assert answer["folder_removed"] is True
    assert not folder.exists()
    assert not (project.data_path / "searches" / "alpha" / "channel_breakout").exists()
    assert strategy_folder.is_dir()
    assert instrument_folder.is_dir()
    assert (project.data_path / "searches" / "alpha").is_dir()
    assert (project.data_path / "searches" / "beta").is_dir()
    assert (project.data_path / "searches").is_dir()


@pytest.mark.parametrize(
    ("extra", "removed", "kept"),
    [
        (
            "searches/alpha/channel_breakout/notes.txt",
            [],
            ["searches/alpha/channel_breakout", "searches/alpha", "searches"],
        ),
        (
            "searches/alpha/notes.txt",
            ["searches/alpha/channel_breakout"],
            ["searches/alpha", "searches"],
        ),
        (
            "searches/notes.txt",
            ["searches/alpha/channel_breakout", "searches/alpha"],
            ["searches"],
        ),
    ],
)
def test_delete_keeps_unknown_user_files_in_parents(tmp_path, extra, removed, kept):
    project = make_project(tmp_path, candles=False, marker=False)
    task, _, folder = prepare_task_folder(project)
    user_file = project.data_path / extra
    user_file.parent.mkdir(parents=True, exist_ok=True)
    user_file.write_text("user", encoding="utf-8")
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is True
    assert not folder.exists()
    assert user_file.read_text(encoding="utf-8") == "user"
    for relative in removed:
        assert not (project.data_path / relative).exists()
    for relative in kept:
        assert (project.data_path / relative).is_dir()


def test_delete_keeps_parent_link_and_outside_folder(tmp_path, make_link):
    project = make_project(tmp_path, candles=False, marker=False)
    task = make_task(project)
    outside = tmp_path / "outside"
    target = outside / "channel_breakout" / f"{task.id:04d}_2026-12-24"
    target.mkdir(parents=True)
    keep = target / "keep.txt"
    keep.write_text("keep", encoding="utf-8")
    (project.data_path / "searches" / "alpha").mkdir(parents=True)
    make_link(project.data_path / "searches" / "alpha" / "channel_breakout", outside)
    update_task(project.data_path, task.id, result_folder=canonical(task.id))
    answer = delete_job(project.root, task.id)
    assert answer["deleted"] is True
    assert answer["folder_removed"] is False
    assert keep.read_text(encoding="utf-8") == "keep"
    assert (project.data_path / "searches" / "alpha" / "channel_breakout").exists()
    assert outside.exists()


@pytest.mark.parametrize("exists", [True, False])
def test_pending_folder_removal_removes_empty_parent_folders(tmp_path, exists):
    project = make_project(tmp_path, candles=False, marker=False)
    relative = "searches/alpha/channel_breakout/0009_2026-12-24"
    folder = project.data_path / relative
    if exists:
        make_folder(project.data_path, relative)
    else:
        folder.parent.mkdir(parents=True)
    insert_pending(project, 9, relative)
    removed = remove_pending_task_folders(project.data_path)
    assert removed == ((folder,) if exists else ())
    assert not folder.exists()
    assert not (project.data_path / "searches").exists()
    assert pending_rows(project) == []


def test_ensure_task_folder_recovers_when_parent_removed_during_creation(
    tmp_path, monkeypatch
):
    project = make_project(tmp_path, candles=False, marker=False)
    relative = "searches/alpha/channel_breakout/0001_2026-12-24"
    target = project.data_path / relative
    original = Path.mkdir
    raced = False

    def racing_mkdir(self, *args, **kwargs):
        nonlocal raced
        if self == target and not raced:
            raced = True
            target.parent.rmdir()
            target.parent.parent.rmdir()
            target.parent.parent.parent.rmdir()
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", racing_mkdir)
    ensure_task_folder(project.data_path, 1, relative)
    assert raced is True
    assert target.is_dir()


def test_ensure_task_folder_recovers_when_parent_disappears_after_mkdir(
    tmp_path, monkeypatch
):
    project = make_project(tmp_path, candles=False, marker=False)
    relative = "searches/alpha/channel_breakout/0001_2026-12-24"
    target = project.data_path / relative
    parent = project.data_path / "searches" / "alpha"
    original = Path.mkdir
    sleeps = []
    monkeypatch.setattr(result_folder_module.time, "sleep", sleeps.append)
    raced = False

    def racing_mkdir(self, *args, **kwargs):
        nonlocal raced
        result = original(self, *args, **kwargs)
        if self == parent and not raced:
            raced = True
            self.rmdir()
        return result

    monkeypatch.setattr(Path, "mkdir", racing_mkdir)
    ensure_task_folder(project.data_path, 1, relative)
    assert raced is True
    assert target.is_dir()
    assert sleeps == [result_folder_module.FOLDER_CREATE_RETRY_SECONDS]


def test_ensure_task_folder_retries_after_permission_error(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False)
    relative = "searches/alpha/channel_breakout/0001_2026-12-24"
    target = project.data_path / relative
    original = Path.mkdir
    sleeps = []
    monkeypatch.setattr(result_folder_module.time, "sleep", sleeps.append)
    failed = False

    def racing_mkdir(self, *args, **kwargs):
        nonlocal failed
        if self == target and not failed:
            failed = True
            raise PermissionError("busy")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", racing_mkdir)
    ensure_task_folder(project.data_path, 1, relative)
    assert failed is True
    assert target.is_dir()
    assert sleeps == [result_folder_module.FOLDER_CREATE_RETRY_SECONDS]


def test_ensure_task_folder_keeps_permanent_permission_error(tmp_path, monkeypatch):
    project = make_project(tmp_path, candles=False, marker=False)
    relative = "searches/alpha/channel_breakout/0001_2026-12-24"
    target = project.data_path / relative
    original = Path.mkdir
    sleeps = []
    monkeypatch.setattr(result_folder_module.time, "sleep", sleeps.append)

    def denying_mkdir(self, *args, **kwargs):
        if self == target:
            raise PermissionError("denied")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", denying_mkdir)
    with pytest.raises(PermissionError, match="denied"):
        ensure_task_folder(project.data_path, 1, relative)
    assert not target.exists()
    assert sleeps == [result_folder_module.FOLDER_CREATE_RETRY_SECONDS] * (
        result_folder_module.FOLDER_CREATE_ATTEMPTS - 1
    )


def test_ensure_task_folder_refuses_link_after_retries(
    tmp_path, monkeypatch, make_link
):
    project = make_project(tmp_path, candles=False, marker=False)
    relative = "searches/alpha/channel_breakout/0001_2026-12-24"
    target = project.data_path / relative
    target.parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    keep = outside / "keep.txt"
    keep.write_text("keep", encoding="utf-8")
    make_link(target, outside)
    sleeps = []
    monkeypatch.setattr(result_folder_module.time, "sleep", sleeps.append)
    with pytest.raises(OSError, match="task folder is not a plain directory"):
        ensure_task_folder(project.data_path, 1, relative)
    assert keep.read_text(encoding="utf-8") == "keep"
    assert target.exists()
    assert sleeps == [result_folder_module.FOLDER_CREATE_RETRY_SECONDS] * (
        result_folder_module.FOLDER_CREATE_ATTEMPTS - 1
    )
