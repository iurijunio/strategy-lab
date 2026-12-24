import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.storage import database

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


def stop_holder(process, release):
    release.write_text("x")
    process.wait(timeout=30)


def test_open_shares_deadline_between_first_read_and_wal(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    sqlite3.connect(folder / "slab.db").close()
    process, release = make_exclusive_holder(folder)
    try:
        monkeypatch.setattr(database, "BUSY_TIMEOUT_MS", 2500)

        def slow_read(connection):
            time.sleep(1.8)
            return database.SCHEMA_VERSION

        monkeypatch.setattr(database, "_validated_version", slow_read)
        started = time.monotonic()
        with pytest.raises(SlabError) as exc_info:
            with database.open_database(folder):
                pass
        elapsed = time.monotonic() - started
        assert exc_info.value.code == "wal_unavailable"
        assert 2.2 <= elapsed < 3.8
    finally:
        stop_holder(process, release)
