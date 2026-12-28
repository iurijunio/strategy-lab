import os
import threading
import time
from pathlib import Path

LOG_LIMIT_BYTES = 1024 * 1024
ROTATION_RETRY_SECONDS = 60.0


def open_log(path: Path, *, newline: str | None = None):
    needs_break = False
    try:
        if path.is_file() and path.stat().st_size > 0:
            with open(path, "rb") as handle:
                handle.seek(-1, os.SEEK_END)
                needs_break = handle.read(1) not in (b"\n", b"\r")
    except OSError:
        needs_break = False
    stream = open(path, "a", encoding="utf-8", buffering=1, newline=newline)
    if needs_break:
        stream.write("\n")
    return stream


def rotate_log(
    log_path: Path,
    backup_path: Path,
    limit_bytes: int = LOG_LIMIT_BYTES,
) -> bool:
    try:
        if log_path.is_file() and log_path.stat().st_size >= limit_bytes:
            os.replace(log_path, backup_path)
            return True
    except OSError:
        pass
    return False


class BoundedLogStream:
    def __init__(
        self,
        log_path: Path,
        backup_path: Path,
        limit_bytes: int = LOG_LIMIT_BYTES,
    ) -> None:
        self._path = Path(log_path)
        self._backup = Path(backup_path)
        self._limit = limit_bytes
        self._lock = threading.RLock()
        self._closed = False
        self._retry_at = None
        self._reopen_at = None
        self._reopen_failures = 0
        rotate_log(self._path, self._backup, self._limit)
        self._stream = open_log(self._path, newline="")
        self._size = self._stream_size(self._stream)

    def write(self, text: str) -> int:
        with self._lock:
            if self._closed:
                raise ValueError("I/O operation on closed file.")
            data = str(text)
            if not data:
                return 0
            if self._stream is None:
                self._try_reopen_locked()
            if self._stream is None:
                return len(data)
            size = len(data.encode("utf-8"))
            try:
                self._stream.write(data)
            except (OSError, ValueError):
                self._drop_stream_locked()
                return len(data)
            self._size += size
            if self._size >= self._limit:
                now = time.monotonic()
                if self._retry_at is None or now >= self._retry_at:
                    if self._rotate_locked():
                        self._retry_at = None
                    else:
                        self._retry_at = now + ROTATION_RETRY_SECONDS
            return len(data)

    def flush(self) -> None:
        with self._lock:
            if self._closed or self._stream is None:
                return
            try:
                self._stream.flush()
            except (OSError, ValueError):
                self._drop_stream_locked()

    def isatty(self) -> bool:
        return False

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._close_stream_locked()

    def _stream_size(self, stream) -> int:
        try:
            return os.fstat(stream.fileno()).st_size
        except OSError:
            return 0

    def _try_reopen_locked(self) -> bool:
        now = time.monotonic()
        if self._reopen_at is not None and now < self._reopen_at:
            return False
        try:
            stream = open_log(self._path, newline="")
        except OSError:
            self._reopen_failures += 1
            if self._reopen_failures >= 2:
                self._reopen_at = now + ROTATION_RETRY_SECONDS
            return False
        self._stream = stream
        self._size = self._stream_size(stream)
        self._reopen_failures = 0
        self._reopen_at = None
        return True

    def _drop_stream_locked(self) -> None:
        stream = self._stream
        self._stream = None
        self._size = 0
        if stream is None:
            return
        try:
            stream.close()
        except (OSError, ValueError):
            pass

    def _close_stream_locked(self) -> None:
        stream = self._stream
        self._stream = None
        self._size = 0
        if stream is None:
            return
        try:
            stream.flush()
        except (OSError, ValueError):
            pass
        try:
            stream.close()
        except (OSError, ValueError):
            pass

    def _rotate_locked(self) -> bool:
        self._close_stream_locked()
        try:
            rotated = rotate_log(self._path, self._backup, self._limit)
        except OSError:
            rotated = False
        self._try_reopen_locked()
        return rotated
