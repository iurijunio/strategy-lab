import hashlib
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.storage import database

ROOT = Path(__file__).resolve().parents[2]
HOLDER_SCRIPT = (
    "import pathlib, sqlite3, sys, time\n"
    "db, ready, release = map(pathlib.Path, sys.argv[1:4])\n"
    "connection = sqlite3.connect(db, isolation_level=None)\n"
    "connection.execute('BEGIN IMMEDIATE')\n"
    "connection.execute('INSERT INTO held VALUES (1)')\n"
    "ready.write_text('x')\n"
    "while not release.exists():\n"
    "    time.sleep(0.01)\n"
    "connection.execute('ROLLBACK')\n"
    "connection.close()\n"
)
EXCLUSIVE_HOLDER_SCRIPT = (
    "import pathlib, sqlite3, sys, time\n"
    "db, ready, release = map(pathlib.Path, sys.argv[1:4])\n"
    "connection = sqlite3.connect(db, isolation_level=None)\n"
    "connection.execute('BEGIN EXCLUSIVE')\n"
    "ready.write_text('x')\n"
    "while not release.exists():\n"
    "    time.sleep(0.01)\n"
    "connection.execute('ROLLBACK')\n"
    "connection.close()\n"
)


def make_holder(folder):
    db = folder / "slab.db"
    connection = sqlite3.connect(db)
    try:
        connection.execute("CREATE TABLE held (value INTEGER)")
        connection.commit()
    finally:
        connection.close()
    ready = folder / "holder-ready"
    release = folder / "holder-release"
    process = subprocess.Popen(
        [sys.executable, "-c", HOLDER_SCRIPT, str(db), str(ready), str(release)]
    )
    deadline = time.monotonic() + 30
    while not ready.exists():
        assert time.monotonic() < deadline
        assert process.poll() is None
        time.sleep(0.01)
    return process, release


def stop_holder(process, release):
    release.write_text("x")
    process.wait(timeout=30)


def make_exclusive_holder(folder):
    db = folder / "slab.db"
    ready = folder / "holder-ready"
    release = folder / "holder-release"
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            EXCLUSIVE_HOLDER_SCRIPT,
            str(db),
            str(ready),
            str(release),
        ]
    )
    deadline = time.monotonic() + 30
    while not ready.exists():
        assert time.monotonic() < deadline
        assert process.poll() is None
        time.sleep(0.01)
    return process, release


def test_four_processes_open_new_database_repeatedly(tmp_path):
    script = (
        "import pathlib, sys, time\n"
        "from strategy_lab.storage import database\n"
        "folder, ready, go = map(pathlib.Path, sys.argv[1:4])\n"
        "ready.write_text('x')\n"
        "while not go.exists():\n"
        "    time.sleep(0.01)\n"
        "with database.open_database(folder) as connection:\n"
        "    version = connection.execute('PRAGMA user_version').fetchone()[0]\n"
        "    assert version == database.SCHEMA_VERSION\n"
        "print('ok')\n"
    )
    for index in range(30):
        folder = tmp_path / f"run-{index}"
        folder.mkdir()
        go = folder / "go"
        ready_paths = [folder / f"ready-{item}" for item in range(4)]
        processes = [
            subprocess.Popen(
                [sys.executable, "-c", script, str(folder), str(ready), str(go)],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for ready in ready_paths
        ]
        deadline = time.monotonic() + 30
        while not all(path.exists() for path in ready_paths):
            assert time.monotonic() < deadline
            for process in processes:
                assert process.poll() is None
            time.sleep(0.01)
        go.write_text("x")
        for process in processes:
            out, err = process.communicate(timeout=60)
            assert process.returncode == 0, err
            assert out.strip() == "ok"


def test_open_waits_for_writer_in_delete_mode(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    process, release = make_holder(folder)
    result = {}
    try:

        def opener():
            started = time.monotonic()
            with database.open_database(folder) as connection:
                result["version"] = connection.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]
                result["mode"] = connection.execute("PRAGMA journal_mode").fetchone()[0]
            result["elapsed"] = time.monotonic() - started

        thread = threading.Thread(target=opener)
        thread.start()
        time.sleep(0.4)
        assert thread.is_alive()
        release.write_text("x")
        thread.join(timeout=30)
        assert not thread.is_alive()
        assert result["version"] == database.SCHEMA_VERSION
        assert str(result["mode"]).strip().lower() == "wal"
        assert result["elapsed"] >= 0.2
    finally:
        stop_holder(process, release)


def test_open_waits_for_exclusive_lock_during_first_read(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    path = folder / "slab.db"
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA user_version = -1")
        connection.commit()
    finally:
        connection.close()
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    process, release = make_exclusive_holder(folder)
    result = {}
    try:

        def opener():
            started = time.monotonic()
            try:
                with database.open_database(folder):
                    pass
            except SlabError as error:
                result["code"] = error.code
            result["elapsed"] = time.monotonic() - started

        thread = threading.Thread(target=opener)
        thread.start()
        time.sleep(0.4)
        assert thread.is_alive()
        release.write_text("x")
        thread.join(timeout=30)
        assert not thread.is_alive()
        assert result["code"] == "schema_invalid"
        assert result["elapsed"] >= 0.2
    finally:
        stop_holder(process, release)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert sorted(item.name for item in folder.iterdir()) == [
        "holder-ready",
        "holder-release",
        "slab.db",
    ]


def test_open_waits_for_exclusive_lock_on_new_database(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    sqlite3.connect(folder / "slab.db").close()
    process, release = make_exclusive_holder(folder)
    result = {}
    try:

        def opener():
            started = time.monotonic()
            with database.open_database(folder) as connection:
                result["version"] = connection.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]
            result["elapsed"] = time.monotonic() - started

        thread = threading.Thread(target=opener)
        thread.start()
        time.sleep(0.4)
        assert thread.is_alive()
        release.write_text("x")
        thread.join(timeout=30)
        assert not thread.is_alive()
        assert result["version"] == database.SCHEMA_VERSION
        assert result["elapsed"] >= 0.2
    finally:
        stop_holder(process, release)


def test_open_fails_after_read_deadline(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    path = folder / "slab.db"
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA user_version = -1")
        connection.commit()
    finally:
        connection.close()
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    process, release = make_exclusive_holder(folder)
    try:
        monkeypatch.setattr(database, "BUSY_TIMEOUT_MS", 250)
        started = time.monotonic()
        with pytest.raises(SlabError) as exc_info:
            with database.open_database(folder):
                pass
        elapsed = time.monotonic() - started
        assert exc_info.value.code == "wal_unavailable"
        assert exc_info.value.hint
        assert 0.2 <= elapsed < 10
    finally:
        stop_holder(process, release)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert sorted(item.name for item in folder.iterdir()) == [
        "holder-ready",
        "holder-release",
        "slab.db",
    ]


def test_open_fails_after_wal_deadline(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    process, release = make_holder(folder)
    try:
        monkeypatch.setattr(database, "BUSY_TIMEOUT_MS", 250)
        started = time.monotonic()
        with pytest.raises(SlabError) as exc_info:
            with database.open_database(folder):
                pass
        elapsed = time.monotonic() - started
        assert exc_info.value.code == "wal_unavailable"
        assert exc_info.value.hint
        assert 0.2 <= elapsed < 10
    finally:
        stop_holder(process, release)
