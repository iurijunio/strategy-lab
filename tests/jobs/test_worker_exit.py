import io
import json
import os
import subprocess
import sys
from pathlib import Path

from job_support import make_project, make_task
from worker_support import wait_for

from strategy_lab.jobs.state.worker_process import (
    WORKER_LOG_LIMIT_BYTES,
    _TaggedStream,
    start_worker,
)
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.storage.queue.tasks import get_task

ROOT = Path(__file__).resolve().parents[2]
HOLD_LOG = (
    "import sys, time\n"
    "from pathlib import Path\n"
    "path = Path(sys.argv[1])\n"
    "ready = Path(sys.argv[2])\n"
    "release = Path(sys.argv[3])\n"
    "handle = open(path, 'ab')\n"
    "ready.write_text('ready', encoding='utf-8')\n"
    "while not release.exists():\n"
    "    time.sleep(0.005)\n"
    "handle.close()\n"
)
OTHER = {
    "code": "other_failure",
    "message": "Another worker failed.",
    "hint": "Not ours.",
    "worker_token": "another-worker-token",
}


def wait_handle_exit(handle, timeout=180):
    wait_for(lambda: not handle.is_alive(), timeout=timeout)
    return handle.exit_result()


def corrupt_db(project):
    for suffix in ("-wal", "-shm", ""):
        path = project.data_path / f"slab.db{suffix}"
        try:
            if path.exists():
                path.unlink()
        except OSError:
            return False
    try:
        (project.data_path / "slab.db").write_bytes(b"not a sqlite database")
    except OSError:
        return False
    return True


def append_error(log_path, payload):
    with open(log_path, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(payload) + "\n")


def test_rotation_failure_while_log_is_open_does_not_block_start(tmp_path):
    project = make_project(tmp_path)
    log_path = project.data_path / "worker.log"
    backup_path = project.data_path / "worker.log.1"
    old = b"old-log-marker\n" + b"x" * WORKER_LOG_LIMIT_BYTES
    log_path.write_bytes(old)
    ready = tmp_path / "holder.ready"
    release = tmp_path / "holder.release"
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLD_LOG, str(log_path), str(ready), str(release)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for(ready.exists, timeout=30)
        handle = start_worker(project.root)
        try:
            assert wait_handle_exit(handle) is None
        finally:
            handle.stop()
    finally:
        release.write_text("go", encoding="utf-8")
        try:
            holder.wait(timeout=30)
        except subprocess.TimeoutExpired:
            holder.kill()
            holder.wait(timeout=10)
    files = [path for path in (log_path, backup_path) if path.exists()]
    assert any(b"old-log-marker" in path.read_bytes() for path in files)


def test_start_worker_uses_custom_device_data_path(tmp_path):
    project = make_project(tmp_path, device={"data_path": "custom-data"})
    handle = start_worker(project.root)
    try:
        assert wait_handle_exit(handle) is None
    finally:
        handle.stop()
    assert (project.root / "custom-data" / "worker.log").is_file()
    assert not (project.data_path / "worker.log").exists()


def test_error_from_another_worker_after_start_is_not_ours(tmp_path):
    project = make_project(tmp_path)
    assert corrupt_db(project)
    handle = start_worker(project.root)
    try:
        result = wait_handle_exit(handle)
        assert result is not None
        assert result["code"] == "schema_invalid"
        append_error(project.data_path / "worker.log", OTHER)
        assert handle.exit_result() == result
    finally:
        handle.stop()


def test_worker_running_stays_normal_when_another_worker_errors_later(tmp_path):
    project = make_project(tmp_path, marker=False)
    task = make_task(project)
    handles = []
    with file_lock(project.data_path / "import.lock"):
        winner = start_worker(project.root)
        handles.append(winner)
        wait_for(
            lambda: (
                getattr(get_task(project.data_path, task.id), "state", None)
                == "running"
            ),
            timeout=180,
        )
        loser = start_worker(project.root)
        handles.append(loser)
        wait_for(lambda: not loser.is_alive(), timeout=180)
        assert loser.exit_result() is None
        wait_for(lambda: corrupt_db(project), timeout=30)
    try:
        wait_for(lambda: not winner.is_alive(), timeout=180)
        winner_result = winner.exit_result()
        assert winner_result is not None
        assert winner_result["code"] == "schema_invalid"
        assert loser.exit_result() is None
    finally:
        for handle in handles:
            handle.stop()


def test_rotated_log_while_worker_runs_still_finds_own_error(tmp_path):
    project = make_project(tmp_path, marker=False)
    task = make_task(project)
    log_path = project.data_path / "worker.log"
    backup_path = project.data_path / "worker.log.1"
    with file_lock(project.data_path / "import.lock"):
        handle = start_worker(project.root)
        try:
            wait_for(
                lambda: (
                    getattr(get_task(project.data_path, task.id), "state", None)
                    == "running"
                ),
                timeout=180,
            )
            try:
                os.replace(log_path, backup_path)
            except OSError:
                pass
            wait_for(lambda: corrupt_db(project), timeout=30)
        except BaseException:
            handle.stop()
            raise
    try:
        result = wait_handle_exit(handle)
        assert result is not None
        assert result["code"] == "schema_invalid"
    finally:
        handle.stop()


def test_exit_result_finds_own_error_in_backup_log(tmp_path):
    project = make_project(tmp_path)
    assert corrupt_db(project)
    handle = start_worker(project.root)
    try:
        result = wait_handle_exit(handle)
        assert result is not None
        assert result["code"] == "schema_invalid"
        log_path = project.data_path / "worker.log"
        backup_path = project.data_path / "worker.log.1"
        os.replace(log_path, backup_path)
        assert handle.exit_result() == result
    finally:
        handle.stop()


def test_partial_log_then_real_error_gives_schema_invalid(tmp_path):
    project = make_project(tmp_path)
    partial = b'{"code": "partial_failure", "message": "cut'
    log_path = project.data_path / "worker.log"
    log_path.write_bytes(partial)
    assert corrupt_db(project)
    handle = start_worker(project.root)
    try:
        result = wait_handle_exit(handle)
    finally:
        handle.stop()
    assert result is not None
    assert result["code"] == "schema_invalid"
    assert partial in log_path.read_bytes()


def test_partial_log_then_worker_running_gives_none(tmp_path):
    project = make_project(tmp_path)
    partial = b'{"code": "partial_failure", "message": "cut'
    log_path = project.data_path / "worker.log"
    log_path.write_bytes(partial)
    with file_lock(project.data_path / "worker.lock"):
        handle = start_worker(project.root)
        try:
            result = wait_handle_exit(handle)
        finally:
            handle.stop()
    assert result is None
    assert partial in log_path.read_bytes()


def test_tagged_stream_flush_emits_tail_without_newline():
    buffer = io.StringIO()
    stream = _TaggedStream(buffer, "token-value")
    payload = json.dumps({"code": "flush_failure", "message": "cut"})
    stream.write(payload)
    assert buffer.getvalue() == ""
    stream.flush()
    line = json.loads(buffer.getvalue())
    assert line["code"] == "flush_failure"
    assert line["message"] == "cut"
    assert line["worker_token"] == "token-value"


def test_exit_result_uses_last_own_tagged_line(tmp_path):
    project = make_project(tmp_path)
    assert corrupt_db(project)
    handle = start_worker(project.root)
    try:
        assert wait_handle_exit(handle)["code"] == "schema_invalid"
        log_path = project.data_path / "worker.log"
        first = {
            "code": "first_own",
            "message": "First own error.",
            "worker_token": handle.token,
        }
        second = {
            "code": "second_own",
            "message": "Second own error.",
            "worker_token": handle.token,
        }
        append_error(log_path, first)
        append_error(log_path, second)
        assert handle.exit_result() == {
            "code": "second_own",
            "message": "Second own error.",
        }
    finally:
        handle.stop()


def test_killed_worker_is_internal_error_despite_other_error_in_log(tmp_path):
    project = make_project(tmp_path, marker=False)
    task = make_task(project)
    log_path = project.data_path / "worker.log"
    with file_lock(project.data_path / "import.lock"):
        handle = start_worker(project.root)
        try:
            wait_for(
                lambda: (
                    getattr(get_task(project.data_path, task.id), "state", None)
                    == "running"
                ),
                timeout=180,
            )
            append_error(log_path, OTHER)
            handle.stop()
            result = handle.exit_result()
        finally:
            handle.stop()
    assert result is not None
    assert result["code"] == "internal_error"
    assert result["message"]
