import ctypes
import os
import shutil
from ctypes import wintypes
from pathlib import Path

import duckdb
import pytest
from job_support import make_project, result_folder

from results_support import TWO_ROUNDS, run_small_search

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage import results as results_module
from strategy_lab.jobs.manage.results import search_results
from strategy_lab.mining.files import round_decode
from strategy_lab.mining.files.results_sql import load_round_into_results
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.mining.files.round_reader import read_round
from strategy_lab.storage.queue.rounds import list_rounds


class RaisingConnection:
    def __init__(self, error):
        self.error = error

    def execute(self, *args, **kwargs):
        raise self.error


class BadTextError(Exception):
    def __str__(self):
        raise RuntimeError("nanobind::str(): conversion error!")


def make_round(tmp_path, name="project"):
    project = make_project(tmp_path, strategy=TWO_ROUNDS, name=name)
    task = run_small_search(project)
    row = list_rounds(project.data_path, task.id)[0]
    folder = project.data_path / result_folder(project, task.id)
    regions_path, lines_path = round_paths(folder, row.round_key)
    return project, task, row, folder, regions_path, lines_path


def lock_exclusive(path):
    if os.name == "nt":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        handle = kernel32.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
        if handle == wintypes.HANDLE(-1).value:
            pytest.skip("cannot open file exclusively")
        return lambda: kernel32.CloseHandle(handle)
    original = os.stat(path).st_mode
    os.chmod(path, 0)
    try:
        if os.access(path, os.R_OK):
            pytest.skip("cannot deny file read permission")
    except BaseException:
        os.chmod(path, original)
        raise
    return lambda: os.chmod(path, original)


def test_missing_file_during_race_is_round_file_not_found(tmp_path, monkeypatch):
    project, task, row, folder, regions_path, lines_path = make_round(tmp_path)
    original_is_file = Path.is_file
    armed = {"deleted": False}

    def racing_is_file(self):
        if self == regions_path and not armed["deleted"]:
            armed["deleted"] = True
            regions_path.unlink()
            return True
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", racing_is_file)
    with pytest.raises(SlabError) as info:
        search_results(project.root, task.id, round_number=1)
    assert info.value.code == "round_file_not_found"
    assert info.value.details["round"] == 1
    assert row.round_key in info.value.message
    assert "Round 1" in info.value.message
    regions_path.write_bytes(
        regions_path.read_bytes()
    ) if regions_path.exists() else None


def test_missing_file_race_in_read_round_is_round_file_not_found(tmp_path, monkeypatch):
    project, task, row, folder, regions_path, lines_path = make_round(tmp_path)
    original_is_file = Path.is_file
    armed = {"deleted": False}

    def racing_is_file(self):
        if self == regions_path and not armed["deleted"]:
            armed["deleted"] = True
            regions_path.unlink()
            return True
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", racing_is_file)
    with pytest.raises(SlabError) as info:
        read_round(folder, row.round_key)
    assert info.value.code == "round_file_not_found"
    assert regions_path.name in info.value.message


@pytest.mark.parametrize(
    "error",
    [
        duckdb.OutOfMemoryException("Out of Memory Error: failed to allocate"),
        MemoryError("memory"),
    ],
)
def test_memory_errors_become_query_memory_limit_with_round(tmp_path, error):
    project, task, row, folder, regions_path, lines_path = make_round(tmp_path)
    with pytest.raises(SlabError) as info:
        load_round_into_results(RaisingConnection(error), folder, 1, row.round_key)
    assert info.value.code == "query_memory_limit"
    assert info.value.hint
    assert "Round 1" in info.value.message
    assert row.round_key in info.value.message
    assert info.value.details["round"] == 1


def test_memory_error_during_query_stage_keeps_task_in_message(tmp_path, monkeypatch):
    project, task, row, folder, regions_path, lines_path = make_round(tmp_path)

    def fail(*args, **kwargs):
        raise duckdb.OutOfMemoryException("Out of Memory Error: query")

    monkeypatch.setattr(results_module, "count_results", fail)
    with pytest.raises(SlabError) as info:
        search_results(project.root, task.id, round_number=1)
    assert info.value.code == "query_memory_limit"
    assert info.value.hint
    assert f"task {task.id}" in info.value.message.lower()


def test_permission_error_is_not_corrupted(tmp_path):
    project, task, row, folder, regions_path, lines_path = make_round(tmp_path)
    release = lock_exclusive(regions_path)
    try:
        with pytest.raises(duckdb.IOException) as info:
            search_results(project.root, task.id, round_number=1)
        assert not isinstance(info.value, SlabError)
        with pytest.raises(duckdb.IOException):
            read_round(folder, row.round_key)
    finally:
        release()


def test_damaged_io_exception_and_base_errors_stay_corrupted(tmp_path):
    project, task, row, folder, regions_path, lines_path = make_round(tmp_path)
    damaged_io = duckdb.IOException(
        f'IO Error: Could not read all bytes from file "{regions_path}": '
        "wanted=100 read=50"
    )
    with pytest.raises(SlabError) as info:
        load_round_into_results(RaisingConnection(damaged_io), folder, 1, row.round_key)
    assert info.value.code == "round_file_corrupted"
    assert "Round 1" in info.value.message
    assert row.round_key in info.value.message
    for error in (
        duckdb.InvalidInputException("Invalid Input Error: No magic bytes"),
        duckdb.Error("Out of buffer"),
    ):
        with pytest.raises(SlabError) as info:
            load_round_into_results(RaisingConnection(error), folder, 1, row.round_key)
        assert info.value.code == "round_file_corrupted"
        assert "Round 1" in info.value.message


def test_other_io_error_is_not_corrupted_and_runtime_error_is_corrupted(tmp_path):
    project, task, row, folder, regions_path, lines_path = make_round(tmp_path)
    access_io = duckdb.IOException(
        f'IO Error: Cannot open file "{regions_path}": permission denied'
    )
    with pytest.raises(duckdb.IOException):
        load_round_into_results(RaisingConnection(access_io), folder, 1, row.round_key)
    runtime = RuntimeError("nanobind::str(): conversion error!")
    with pytest.raises(SlabError) as info:
        load_round_into_results(RaisingConnection(runtime), folder, 1, row.round_key)
    assert info.value.code == "round_file_corrupted"
    assert "Round 1" in info.value.message
    assert row.round_key in info.value.message


def test_damaged_file_really_makes_duckdb_raise_runtime_error(tmp_path):
    project, task, row, folder, regions_path, lines_path = make_round(tmp_path)
    damaged = bytearray(regions_path.read_bytes())
    damaged[int(len(damaged) * 0.5)] ^= 0xFF
    regions_path.write_bytes(bytes(damaged))
    connection = duckdb.connect(":memory:")
    try:
        with pytest.raises(RuntimeError, match="nanobind"):
            connection.read_parquet(str(regions_path))
    finally:
        connection.close()
    with pytest.raises(SlabError) as info:
        search_results(project.root, task.id, round_number=1)
    assert info.value.code == "round_file_corrupted"
    assert info.value.details["round"] == 1


def test_safe_error_text_handles_exception_with_failing_str():
    assert round_decode.safe_error_text(BadTextError()) == "BadTextError"
