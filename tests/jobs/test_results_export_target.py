import os
from pathlib import Path

import pytest
from job_support import make_project, result_folder

from results_support import TWO_ROUNDS, run_small_search

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.results import export_search_results


def expect_export_failed(func, *args, **kwargs):
    with pytest.raises(SlabError) as info:
        func(*args, **kwargs)
    assert info.value.code == "export_failed"
    assert info.value.message and info.value.hint
    return info.value


def test_export_refuses_any_target_inside_data_path(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    db = project.data_path / "slab.db"
    db_before = db.read_bytes()
    task_folder = project.data_path / result_folder(project, task.id)
    victims = [
        project.data_path / "victim.csv",
        project.data_path / "candles" / "alpha" / "victim.csv",
        task_folder / "victim.csv",
        task_folder / ".." / ".." / "escape.csv",
        project.data_path / ".." / "data" / "through_dot.csv",
    ]
    for target in victims:
        for replace in (False, True):
            expect_export_failed(
                export_search_results,
                project.root,
                task.id,
                target,
                replace=replace,
            )
            assert not Path(target).exists() or target == db
    assert db.read_bytes() == db_before
    assert not (tmp_path / "escape.csv").exists()
    assert not (project.root / "data" / "through_dot.csv").exists()
    if os.name == "nt":
        mixed = Path(str(project.data_path).swapcase()) / "mixed.csv"
        expect_export_failed(
            export_search_results, project.root, task.id, mixed, replace=True
        )
        assert not mixed.exists()


def test_export_refuses_links_and_junctions_into_data_path(tmp_path, make_link):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    outside = tmp_path / "outside"
    outside.mkdir()
    into_data = outside / "into_data"
    make_link(into_data, project.data_path)
    expect_export_failed(
        export_search_results,
        project.root,
        task.id,
        into_data / "victim.csv",
        replace=True,
    )
    assert not (project.data_path / "victim.csv").exists()
    out_of_data = project.data_path / "out_link"
    make_link(out_of_data, outside)
    expect_export_failed(
        export_search_results,
        project.root,
        task.id,
        out_of_data / "victim.csv",
        replace=True,
    )
    assert not (outside / "victim.csv").exists()
    expect_export_failed(
        export_search_results,
        project.root,
        task.id,
        project.data_path / "candles",
        replace=True,
    )


def _short_path(path):
    import ctypes

    buffer = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, 32768)
    return Path(buffer.value) if size else None


def _admin_share_path(path):
    drive, rest = os.path.splitdrive(str(path))
    letter = drive.rstrip(":").upper()
    return Path(f"\\\\localhost\\{letter}${rest}")


def _admin_share_available(path):
    try:
        return os.path.exists(str(_admin_share_path(path)))
    except OSError:
        return False


def test_samefile_proves_alternate_windows_path_forms(tmp_path):
    if os.name != "nt":
        pytest.skip("windows path forms")
    data = tmp_path / "data"
    data.mkdir()
    extended = Path("\\\\?\\" + str(data))
    assert os.path.samefile(extended, data)
    if not _admin_share_available(data):
        pytest.skip("admin share is not available")
    unc = _admin_share_path(data)
    extended_unc = Path("\\\\?\\UNC\\localhost\\" + str(unc)[len("\\\\localhost\\") :])
    assert os.path.samefile(unc, data)
    assert os.path.samefile(extended_unc, data)


def test_export_refuses_windows_path_forms_and_short_names(tmp_path):
    if os.name != "nt":
        pytest.skip("windows path forms")
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    db = project.data_path / "slab.db"
    db_before = db.read_bytes()
    extended_targets = [
        Path("\\\\?\\" + str(project.data_path / "victim.csv")),
        Path("\\\\?\\" + str(db)),
    ]
    short = _short_path(project.data_path)
    if short is not None and str(short) != str(project.data_path):
        extended_targets.extend([short / "victim.csv", short / "slab.db"])
    for target in extended_targets:
        for replace in (False, True):
            expect_export_failed(
                export_search_results,
                project.root,
                task.id,
                target,
                replace=replace,
            )
    assert db.read_bytes() == db_before
    assert not (project.data_path / "victim.csv").exists()


def test_export_refuses_windows_admin_share_paths(tmp_path):
    if os.name != "nt":
        pytest.skip("windows path forms")
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    if not _admin_share_available(project.data_path):
        pytest.skip("admin share is not available")
    db = project.data_path / "slab.db"
    db_before = db.read_bytes()
    unc_root = _admin_share_path(project.data_path)
    unc_text = str(unc_root)
    extended_unc_root = Path(
        "\\\\?\\UNC\\localhost\\" + unc_text[len("\\\\localhost\\") :]
    )
    for target in (
        unc_root / "victim.csv",
        unc_root / "slab.db",
        extended_unc_root / "victim.csv",
        extended_unc_root / "slab.db",
    ):
        for replace in (False, True):
            expect_export_failed(
                export_search_results,
                project.root,
                task.id,
                target,
                replace=replace,
            )
    assert db.read_bytes() == db_before
    assert not (project.data_path / "victim.csv").exists()


def test_export_refuses_identity_errors_and_target_links(
    tmp_path, monkeypatch, make_link
):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    outside = tmp_path / "outside"
    outside.mkdir()
    ordinary = outside / "out.csv"
    original = os.path.samefile

    def fail(left, right):
        raise OSError("identity unavailable")

    monkeypatch.setattr(os.path, "samefile", fail)
    expect_export_failed(
        export_search_results, project.root, task.id, ordinary, replace=True
    )
    assert not ordinary.exists()
    monkeypatch.setattr(os.path, "samefile", original)
    link = outside / "target_link"
    make_link(link, project.data_path)
    expect_export_failed(
        export_search_results, project.root, task.id, link, replace=True
    )
    try:
        file_link = outside / "slab_link.csv"
        os.symlink(project.data_path / "slab.db", file_link)
    except (OSError, NotImplementedError):
        file_link = None
    if file_link is not None:
        for replace in (False, True):
            expect_export_failed(
                export_search_results,
                project.root,
                task.id,
                file_link,
                replace=replace,
            )


def test_export_refuses_directory_and_missing_parent(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    directory = tmp_path / "folder"
    directory.mkdir()
    marker = directory / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    for replace in (False, True):
        expect_export_failed(
            export_search_results,
            project.root,
            task.id,
            directory,
            replace=replace,
        )
        assert not marker.read_text(encoding="utf-8") != "keep"
    missing_parent = tmp_path / "missing" / "out.csv"
    for replace in (False, True):
        expect_export_failed(
            export_search_results,
            project.root,
            task.id,
            missing_parent,
            replace=replace,
        )
        assert not (tmp_path / "missing").exists()
    existing = tmp_path / "existing.csv"
    existing.write_text("old", encoding="utf-8")
    with pytest.raises(SlabError) as info:
        export_search_results(project.root, task.id, existing)
    assert info.value.code == "export_file_exists"
    assert existing.read_text(encoding="utf-8") == "old"
    assert (
        export_search_results(project.root, task.id, existing, replace=True)["replaced"]
        is True
    )
    assert existing.read_text(encoding="utf-8") != "old"
