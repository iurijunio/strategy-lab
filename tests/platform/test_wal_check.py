import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.platform import wal_check

GATE_SCRIPT = (
    "import sqlite3, sys, time\n"
    "from pathlib import Path\n"
    "db = Path(sys.argv[1])\n"
    "gate = Path(sys.argv[2])\n"
    "ready = Path(sys.argv[3])\n"
    "other = Path(sys.argv[4])\n"
    "writer = int(sys.argv[5])\n"
    "rows = int(sys.argv[6])\n"
    "if writer == 0:\n"
    "    time.sleep(0.3)\n"
    "ready.write_text('r', encoding='utf-8')\n"
    "deadline = time.monotonic() + 5\n"
    "while not gate.exists():\n"
    "    if time.monotonic() > deadline:\n"
    "        sys.exit(4)\n"
    "    time.sleep(0.01)\n"
    "if writer == 1 and not other.exists():\n"
    "    sys.exit(5)\n"
    "conn = sqlite3.connect(db, isolation_level=None)\n"
    "conn.execute('PRAGMA busy_timeout = 5000')\n"
    "for seq in range(rows):\n"
    "    conn.execute('BEGIN IMMEDIATE')\n"
    "    conn.execute(\n"
    "        'INSERT INTO writes (writer, seq) VALUES (?, ?)', (writer, seq)\n"
    "    )\n"
    "    conn.execute('COMMIT')\n"
    "conn.close()\n"
)


def _pid_alive(pid):
    if sys.platform == "win32":
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
            capture_output=True,
            text=True,
        )
        return f'"{pid}"' in result.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _wait_dead(pid, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.05)
    return not _pid_alive(pid)


def test_check_wal_succeeds_and_leaves_data_folder_empty(tmp_path):
    wal_check.check_wal(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_check_wal_keeps_existing_files_untouched(tmp_path):
    keep = tmp_path / "keep.txt"
    keep.write_text("important", encoding="utf-8")
    other = tmp_path / "sub"
    other.mkdir()
    (other / "file.bin").write_bytes(b"\x00\x01")

    wal_check.check_wal(tmp_path)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["keep.txt", "sub"]
    assert keep.read_text(encoding="utf-8") == "important"
    assert (other / "file.bin").read_bytes() == b"\x00\x01"


def test_check_wal_rejects_journal_mode_not_wal(tmp_path, monkeypatch):
    monkeypatch.setattr(wal_check, "_enable_wal", lambda conn: "delete")
    with pytest.raises(SlabError) as exc_info:
        wal_check.check_wal(tmp_path)
    assert exc_info.value.code == "wal_unavailable"
    assert "delete" in exc_info.value.message
    assert list(tmp_path.iterdir()) == []


def test_check_wal_reports_writer_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(
        wal_check,
        "_writer_command",
        lambda *args: [sys.executable, "-c", "import sys; sys.exit(3)"],
    )
    with pytest.raises(SlabError) as exc_info:
        wal_check.check_wal(tmp_path)
    assert exc_info.value.code == "wal_unavailable"
    assert "writer" in exc_info.value.message.lower()
    assert list(tmp_path.iterdir()) == []


def test_check_wal_kills_hanging_writer(tmp_path, monkeypatch):
    monkeypatch.setattr(wal_check, "WRITER_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(
        wal_check,
        "_writer_command",
        lambda *args: [sys.executable, "-c", "import time; time.sleep(60)"],
    )
    started = time.monotonic()
    with pytest.raises(SlabError) as exc_info:
        wal_check.check_wal(tmp_path)
    assert exc_info.value.code == "wal_unavailable"
    assert "timeout" in exc_info.value.message.lower() or (
        "timed out" in exc_info.value.message.lower()
    )
    assert time.monotonic() - started < 15
    assert list(tmp_path.iterdir()) == []


def test_check_wal_detects_missing_rows(tmp_path, monkeypatch):
    def fake(db, gate, ready, writer, rows):
        code = (
            "import sys, time\n"
            "from pathlib import Path\n"
            "Path(sys.argv[1]).write_text('r', encoding='utf-8')\n"
            "deadline = time.monotonic() + 20\n"
            "while not Path(sys.argv[2]).exists() and time.monotonic() < deadline:\n"
            "    time.sleep(0.01)\n"
        )
        return [sys.executable, "-c", code, str(ready), str(gate)]

    monkeypatch.setattr(wal_check, "_writer_command", fake)
    with pytest.raises(SlabError) as exc_info:
        wal_check.check_wal(tmp_path)
    assert exc_info.value.code == "wal_unavailable"
    assert "missing" in exc_info.value.message.lower()
    assert list(tmp_path.iterdir()) == []


def test_check_wal_failure_keeps_existing_file(tmp_path, monkeypatch):
    keep = tmp_path / "keep.txt"
    keep.write_text("stay", encoding="utf-8")
    monkeypatch.setattr(wal_check, "_enable_wal", lambda conn: "off")
    with pytest.raises(SlabError):
        wal_check.check_wal(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["keep.txt"]
    assert keep.read_text(encoding="utf-8") == "stay"


def test_gate_waits_for_both_writers(tmp_path, monkeypatch):
    def fake(db, gate, ready, writer, rows):
        other = Path(ready).parent / f"ready-{1 - writer}"
        return [
            sys.executable,
            "-c",
            GATE_SCRIPT,
            str(db),
            str(gate),
            str(ready),
            str(other),
            str(writer),
            str(rows),
        ]

    monkeypatch.setattr(wal_check, "_writer_command", fake)
    wal_check.check_wal(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_writer_dying_before_ready_fails_and_leaves_no_process(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    pid_file = tmp_path / "survivor.pid"
    monkeypatch.setattr(wal_check, "WRITER_TIMEOUT_SECONDS", 20.0)

    def fake(db, gate, ready, writer, rows):
        if writer == 0:
            code = (
                "import sys, time\n"
                "from pathlib import Path\n"
                "p = Path(sys.argv[1])\n"
                "deadline = time.monotonic() + 5\n"
                "while not p.exists() and time.monotonic() < deadline:\n"
                "    time.sleep(0.01)\n"
                "sys.exit(3)\n"
            )
            return [sys.executable, "-c", code, str(pid_file)]
        code = (
            "import os, sys, time\n"
            "from pathlib import Path\n"
            "Path(sys.argv[1]).write_text(str(os.getpid()), encoding='utf-8')\n"
            "time.sleep(60)\n"
        )
        return [sys.executable, "-c", code, str(pid_file)]

    monkeypatch.setattr(wal_check, "_writer_command", fake)
    started = time.monotonic()
    with pytest.raises(SlabError) as exc_info:
        wal_check.check_wal(data)
    assert exc_info.value.code == "wal_unavailable"
    assert "writer" in exc_info.value.message.lower()
    assert time.monotonic() - started < 10
    pid = int(pid_file.read_text(encoding="utf-8").strip())
    assert _wait_dead(pid)
    assert list(data.iterdir()) == []


def test_writer_never_ready_times_out_and_leaves_no_process(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    pids = tmp_path / "pids"
    pids.mkdir()
    monkeypatch.setattr(wal_check, "WRITER_TIMEOUT_SECONDS", 5.0)

    def fake(db, gate, ready, writer, rows):
        code = (
            "import os, sys, time\n"
            "from pathlib import Path\n"
            "Path(sys.argv[1]).write_text(str(os.getpid()), encoding='utf-8')\n"
            "time.sleep(60)\n"
        )
        return [sys.executable, "-c", code, str(pids / f"{writer}.pid")]

    monkeypatch.setattr(wal_check, "_writer_command", fake)
    with pytest.raises(SlabError) as exc_info:
        wal_check.check_wal(data)
    error = exc_info.value
    assert error.code == "wal_unavailable"
    lowered = error.message.lower()
    assert "ready" in lowered or "timed out" in lowered
    for writer in range(2):
        pid = int((pids / f"{writer}.pid").read_text(encoding="utf-8").strip())
        assert _wait_dead(pid)
    assert list(data.iterdir()) == []


def test_second_writer_failing_to_start_stops_the_first(tmp_path, monkeypatch):
    started = []
    original = wal_check._start_writer

    def fake(db, gate, ready, writer):
        if writer == 1:
            raise OSError("cannot start")
        process = original(db, gate, ready, writer)
        started.append(process)
        return process

    monkeypatch.setattr(wal_check, "_start_writer", fake)
    with pytest.raises(SlabError) as exc_info:
        wal_check.check_wal(tmp_path)
    assert exc_info.value.code == "wal_unavailable"
    assert "cannot start" in exc_info.value.message
    assert len(started) == 1
    assert started[0].returncode is not None
    assert list(tmp_path.iterdir()) == []


def test_remove_failure_on_success_raises_naming_folder(tmp_path, monkeypatch):
    def fail(folder, *args, **kwargs):
        raise OSError("locked")

    monkeypatch.setattr(wal_check.shutil, "rmtree", fail)
    monkeypatch.setattr(wal_check.time, "sleep", lambda *_: None)
    with pytest.raises(SlabError) as exc_info:
        wal_check.check_wal(tmp_path)
    error = exc_info.value
    assert error.code == "wal_unavailable"
    assert str(tmp_path) in error.message
    assert "remove" in error.message.lower()


def test_remove_failure_on_error_keeps_original_error(tmp_path, monkeypatch):
    def fail(folder, *args, **kwargs):
        raise OSError("locked")

    monkeypatch.setattr(wal_check, "_enable_wal", lambda conn: "delete")
    monkeypatch.setattr(wal_check.shutil, "rmtree", fail)
    monkeypatch.setattr(wal_check.time, "sleep", lambda *_: None)
    with pytest.raises(SlabError) as exc_info:
        wal_check.check_wal(tmp_path)
    error = exc_info.value
    assert error.code == "wal_unavailable"
    assert "delete" in error.message
