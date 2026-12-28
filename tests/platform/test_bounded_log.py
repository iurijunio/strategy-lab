import logging
import threading
import time

import pytest

from strategy_lab.platform import bounded_log


def test_stream_rotates_while_writing_from_threads_without_losing_lines(
    tmp_path, monkeypatch
):
    log_path = tmp_path / "api.log"
    backup_path = tmp_path / "api.log.1"
    limit = 1024
    original_rotate = bounded_log.rotate_log
    rotations = []
    dropped = []

    def tracking_rotate(log_file, backup_file, limit_bytes=limit):
        if backup_file.is_file():
            dropped.append(backup_file.read_text(encoding="utf-8"))
        time.sleep(0.005)
        result = original_rotate(log_file, backup_file, limit_bytes)
        if result:
            rotations.append(True)
        return result

    monkeypatch.setattr(bounded_log, "rotate_log", tracking_rotate)
    stream = bounded_log.BoundedLogStream(log_path, backup_path, limit)
    expected = []
    errors = []
    barrier = threading.Barrier(4)

    def worker(thread_id):
        try:
            barrier.wait()
            for index in range(40):
                line = f"line-{thread_id}-{index:03d}-" + "x" * 20 + "\n"
                stream.write(line)
                expected.append(line)
                if index % 5 == 0:
                    stream.flush()
        except Exception as exc:
            errors.append(exc)

    threads = [
        threading.Thread(target=worker, args=(thread_id,)) for thread_id in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    stream.close()

    assert errors == []
    assert len(rotations) >= 2
    snapshots = [
        log_path.read_text(encoding="utf-8"),
        backup_path.read_text(encoding="utf-8"),
        *dropped,
    ]
    lines = []
    for text in snapshots:
        assert text.endswith("\n") or text == ""
        lines.extend(line for line in text.splitlines() if line)
    assert len(lines) == len(set(lines))
    assert set(lines) == {line.rstrip("\n") for line in expected}
    longest = max(len(line.encode("utf-8")) for line in expected)
    assert log_path.stat().st_size <= limit + longest
    assert backup_path.stat().st_size <= limit + longest


def test_stream_keeps_appending_when_rotation_is_blocked(tmp_path, monkeypatch):
    log_path = tmp_path / "api.log"
    backup_path = tmp_path / "api.log.1"
    attempts = []

    def held(source, destination):
        attempts.append((str(source), str(destination)))
        raise PermissionError("log file is held by another process")

    monkeypatch.setattr(bounded_log.os, "replace", held)
    stream = bounded_log.BoundedLogStream(log_path, backup_path, 256)
    lines = [f"line-{index:04d}-" + "y" * 20 + "\n" for index in range(60)]
    for line in lines:
        stream.write(line)
    stream.flush()
    stream.close()

    assert log_path.read_text(encoding="utf-8") == "".join(lines)
    assert len(attempts) == 1


def test_logging_handler_stays_valid_after_rotation(tmp_path):
    log_path = tmp_path / "api.log"
    backup_path = tmp_path / "api.log.1"
    stream = bounded_log.BoundedLogStream(log_path, backup_path, 512)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = logging.getLogger("bounded-log-handler-test")
    logger.propagate = False
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        for index in range(40):
            logger.info("entry-%04d-%s", index, "z" * 20)
        stream.flush()
    finally:
        logger.removeHandler(handler)
        stream.close()
    assert backup_path.is_file()
    combined = log_path.read_text(encoding="utf-8") + backup_path.read_text(
        encoding="utf-8"
    )
    assert "entry-0039-" in combined
    assert log_path.stat().st_size <= 512 + 64
    assert backup_path.stat().st_size <= 512 + 64


def test_non_ascii_line_uses_utf8_bytes_for_rotation_and_raw_newlines(tmp_path):
    log_path = tmp_path / "api.log"
    backup_path = tmp_path / "api.log.1"
    line = "é" * 60 + "\n"
    assert len(line) == 61
    assert len(line.encode("utf-8")) == 121
    stream = bounded_log.BoundedLogStream(log_path, backup_path, 100)
    stream.write(line)
    stream.flush()
    stream.close()
    assert backup_path.read_bytes() == line.encode("utf-8")
    assert log_path.read_bytes() == b""


def test_reopen_fails_once_then_recovers(tmp_path, monkeypatch):
    log_path = tmp_path / "api.log"
    backup_path = tmp_path / "api.log.1"
    original = bounded_log.open_log
    calls = []

    def flaky(path, *, newline=None):
        calls.append(path)
        if len(calls) == 2:
            raise OSError("cannot reopen log")
        return original(path, newline=newline)

    monkeypatch.setattr(bounded_log, "open_log", flaky)
    stream = bounded_log.BoundedLogStream(log_path, backup_path, 256)
    first = "a" * 200 + "\n"
    second = "b" * 200 + "\n"
    third = "c" * 200 + "\n"
    stream.write(first)
    stream.write(second)
    stream.write(third)
    stream.flush()
    stream.close()
    stream.close()
    assert len(calls) >= 3
    assert backup_path.read_text(encoding="utf-8") == first + second
    assert log_path.read_text(encoding="utf-8") == third


def test_reopen_keeps_failing_flush_and_close_are_safe(tmp_path, monkeypatch):
    log_path = tmp_path / "api.log"
    backup_path = tmp_path / "api.log.1"
    original = bounded_log.open_log
    calls = []

    def broken(path, *, newline=None):
        calls.append(path)
        if len(calls) == 1:
            return original(path, newline=newline)
        raise OSError("cannot reopen log")

    monkeypatch.setattr(bounded_log, "open_log", broken)
    stream = bounded_log.BoundedLogStream(log_path, backup_path, 256)
    line = "x" * 200 + "\n"
    for _ in range(30):
        stream.write(line)
    stream.flush()
    stream.close()
    stream.flush()
    stream.close()
    assert calls == [log_path, log_path, log_path]
    with pytest.raises(ValueError):
        stream.write("late\n")


class _FlushFailStream:
    def __init__(self, inner):
        self._inner = inner

    def write(self, data):
        return self._inner.write(data)

    def flush(self):
        raise OSError("flush failed")

    def close(self):
        self._inner.close()

    def fileno(self):
        return self._inner.fileno()


def test_flush_error_does_not_raise_to_callers(tmp_path, monkeypatch):
    log_path = tmp_path / "api.log"
    backup_path = tmp_path / "api.log.1"
    original = bounded_log.open_log

    def wrapped(path, *, newline=None):
        return _FlushFailStream(original(path, newline=newline))

    monkeypatch.setattr(bounded_log, "open_log", wrapped)
    stream = bounded_log.BoundedLogStream(log_path, backup_path, 1024)
    stream.write("hello\n")
    stream.flush()
    stream.flush()
    stream.close()
    stream.close()
