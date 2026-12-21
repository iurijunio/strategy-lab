import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from strategy_lab.errors import SlabError

WRITER_MODULE = "strategy_lab.platform.wal_writer"
WRITER_COUNT = 2
WRITER_ROWS = 20
WRITER_TIMEOUT_SECONDS = 30.0
HINT = (
    "Use a local data folder that supports SQLite WAL, or update SQLite with `uv sync`."
)


def check_wal(data_path: Path | str) -> None:
    folder = None
    processes: list[subprocess.Popen] = []
    failure: SlabError | None = None
    try:
        base = Path(data_path)
        if not base.is_dir():
            raise _error(f"data path {base} is not a directory")
        folder = Path(tempfile.mkdtemp(prefix="wal-check-", dir=base))
        db_path = folder / "check.db"
        _prepare_database(db_path)
        gate_path = folder / "gate"
        ready_paths = [folder / f"ready-{writer}" for writer in range(WRITER_COUNT)]
        for writer, ready_path in enumerate(ready_paths):
            processes.append(_start_writer(db_path, gate_path, ready_path, writer))
        _wait_until_ready(processes, ready_paths)
        gate_path.write_text("go", encoding="utf-8")
        _wait_writers(processes)
        _verify(db_path)
    except SlabError as exc:
        failure = exc
    except Exception as exc:
        failure = _error(str(exc))
    finally:
        _stop_processes(processes)
    if folder is not None and not _remove_folder(folder):
        if failure is None:
            failure = _error(f"could not remove temporary folder {folder}")
    if failure is not None:
        raise failure


def _prepare_database(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        mode = _enable_wal(conn)
        if str(mode).strip().lower() != "wal":
            raise _error(f"journal mode is {mode!r}, expected 'wal'")
        conn.execute(
            "CREATE TABLE writes (writer INTEGER NOT NULL, seq INTEGER NOT NULL,"
            " PRIMARY KEY (writer, seq))"
        )
        conn.commit()
    finally:
        conn.close()


def _enable_wal(conn: sqlite3.Connection) -> str:
    row = conn.execute("PRAGMA journal_mode=WAL").fetchone()
    return str(row[0]) if row else ""


def _writer_command(
    db_path: Path,
    gate_path: Path,
    ready_path: Path,
    writer: int,
    rows: int = WRITER_ROWS,
) -> list[str]:
    return [
        sys.executable,
        "-m",
        WRITER_MODULE,
        str(db_path),
        str(gate_path),
        str(ready_path),
        str(writer),
        str(rows),
    ]


def _start_writer(
    db_path: Path,
    gate_path: Path,
    ready_path: Path,
    writer: int,
) -> subprocess.Popen:
    command = _writer_command(
        db_path,
        gate_path,
        ready_path,
        writer,
        WRITER_ROWS,
    )
    return subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def _wait_until_ready(
    processes: list[subprocess.Popen],
    ready_paths: list[Path],
) -> None:
    deadline = time.monotonic() + WRITER_TIMEOUT_SECONDS
    while True:
        if all(path.exists() for path in ready_paths):
            return
        for index, process in enumerate(processes):
            if process.poll() is not None:
                detail = _read_stderr(process)
                _kill_all(processes)
                raise _error(
                    f"writer {index} exited before ready with code"
                    f" {process.returncode}: {detail}"
                )
        if time.monotonic() >= deadline:
            _kill_all(processes)
            raise _error("writers timed out before becoming ready")
        time.sleep(0.01)


def _wait_writers(processes: list[subprocess.Popen]) -> None:
    deadline = time.monotonic() + WRITER_TIMEOUT_SECONDS
    for process in processes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _kill_all(processes)
            raise _error("writer timed out")
        try:
            process.wait(timeout=remaining)
        except subprocess.TimeoutExpired as exc:
            _kill_all(processes)
            raise _error("writer timed out") from exc
        if process.returncode != 0:
            detail = _read_stderr(process)
            _kill_all(processes)
            raise _error(f"writer failed with code {process.returncode}: {detail}")


def _read_stderr(process: subprocess.Popen) -> str:
    if process.stderr is None:
        return ""
    data = process.stderr.read()
    process.stderr.close()
    if not data:
        return ""
    return data.decode("utf-8", errors="replace").strip()


def _kill_all(processes: list[subprocess.Popen]) -> None:
    for process in processes:
        if process.poll() is None:
            process.kill()
    for process in processes:
        if process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass


def _stop_processes(processes: list[subprocess.Popen]) -> None:
    _kill_all(processes)
    for process in processes:
        if process.stderr is not None and not process.stderr.closed:
            process.stderr.close()


def _verify(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        rows = set(conn.execute("SELECT writer, seq FROM writes").fetchall())
        expected = {
            (writer, seq)
            for writer in range(WRITER_COUNT)
            for seq in range(WRITER_ROWS)
        }
        missing = expected - rows
        if missing:
            raise _error(f"missing {len(missing)} rows after concurrent writes")
        result = conn.execute("PRAGMA integrity_check").fetchone()
        if not result or str(result[0]).strip().lower() != "ok":
            detail = result[0] if result else "no result"
            raise _error(f"integrity check failed: {detail}")
    finally:
        conn.close()


def _remove_folder(folder: Path) -> bool:
    for _ in range(20):
        if not folder.exists():
            return True
        try:
            shutil.rmtree(folder)
            return True
        except OSError:
            time.sleep(0.05)
    return not folder.exists()


def _error(reason: str) -> SlabError:
    return SlabError("wal_unavailable", f"WAL check failed: {reason}", HINT)
