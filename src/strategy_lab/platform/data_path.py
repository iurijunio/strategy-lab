import posixpath
import sys
import tempfile
from pathlib import Path, PurePosixPath

from strategy_lab.errors import SlabError

BLOCKED_LINUX_ROOTS = {"sdcard", "storage"}
HINT = "Set data_path in configs/device.json to a writable folder outside /sdcard and /storage."


def is_blocked_linux_path(path: PurePosixPath) -> bool:
    parts = path.parts
    return len(parts) >= 2 and parts[0] == "/" and parts[1] in BLOCKED_LINUX_ROOTS


def resolve_data_path(root: Path | str, value: Path | str) -> Path:
    candidate = Path(value)
    if candidate.is_absolute():
        return candidate
    return Path(root) / candidate


def check_data_path(path: Path | str, system: str = sys.platform) -> Path:
    target = Path(path)
    try:
        if "\0" in str(target):
            raise ValueError("embedded null byte")
        if system.startswith("linux"):
            _reject_blocked(target)
    except (OSError, ValueError) as exc:
        raise SlabError(
            "data_path_unusable",
            f"Data path {target} is not usable: {exc}",
            HINT,
        ) from None
    return target


def prepare_data_path(path: Path | str, system: str = sys.platform) -> Path:
    target = check_data_path(path, system)
    try:
        target.mkdir(parents=True, exist_ok=True)
        if not target.is_dir():
            raise SlabError(
                "data_path_unusable",
                f"Data path {target} is not a directory",
                HINT,
            )
        with tempfile.TemporaryFile(dir=target):
            pass
    except (OSError, ValueError) as exc:
        raise SlabError(
            "data_path_unusable",
            f"Data path {target} is not usable: {exc}",
            HINT,
        ) from exc
    return target


def _reject_blocked(path: Path) -> None:
    normalized = _normalize_posix(_to_posix(path))
    if is_blocked_linux_path(normalized):
        raise _blocked_error(path)
    resolved = _normalize_posix(_to_posix(path.resolve()))
    if is_blocked_linux_path(resolved):
        raise _blocked_error(path)


def _to_posix(path: Path) -> str:
    return str(path).replace("\\", "/")


def _normalize_posix(text: str) -> PurePosixPath:
    normalized = posixpath.normpath(text)
    while normalized.startswith("//"):
        normalized = normalized[1:]
    return PurePosixPath(normalized)


def _blocked_error(path: Path) -> SlabError:
    return SlabError(
        "data_path_unusable",
        f"Data path {path} is inside /sdcard or /storage, which is not usable on Linux",
        HINT,
    )
