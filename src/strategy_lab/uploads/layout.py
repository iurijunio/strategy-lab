import errno
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.platform.data_path import resolve_data_path
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.platform.links import is_link, remove_path
from strategy_lab.uploads.constants import (
    LINK_HINT,
    PARQUET_SUFFIX,
    UPLOAD_PREFIX,
)

_NAME = re.compile(r"[a-z0-9_-]{1,64}")


def data_path(root: Path) -> Path:
    value = load_config(Path(root), "device").fields["data_path"].value
    return resolve_data_path(Path(root).absolute(), value)


def source_path(root: Path) -> Path:
    value = load_config(Path(root), "import").fields["source_path"].value
    return resolve_data_path(Path(root).absolute(), value)


def refuse_link(path: Path) -> None:
    if is_link(path):
        raise SlabError(
            "source_invalid",
            f"Source path '{path}' is a link.",
            LINK_HINT,
        )


def format_moment(micros: int) -> str:
    import numpy as np

    return str(np.datetime_as_string(np.datetime64(micros, "us"), unit="s"))


def upload_name(filename: str) -> str | None:
    if not filename.startswith(UPLOAD_PREFIX) or not filename.endswith(PARQUET_SUFFIX):
        return None
    name = filename[len(UPLOAD_PREFIX) : -len(PARQUET_SUFFIX)]
    return name if _NAME.fullmatch(name) is not None else None


def iter_year_dirs(folder: Path):
    if not folder.is_dir() or is_link(folder):
        return
    for entry in sorted(folder.iterdir()):
        if not entry.name.startswith("year="):
            continue
        refuse_link(entry)
        if entry.is_dir():
            yield entry


def existing_parts(folder: Path, name: str) -> list[Path]:
    filename = f"{UPLOAD_PREFIX}{name}{PARQUET_SUFFIX}"
    found = []
    for year_dir in iter_year_dirs(folder):
        path = year_dir / filename
        if os.path.lexists(path):
            refuse_link(path)
            found.append(path)
    return found


def ensure_dir(path: Path, created: list[Path]) -> None:
    if is_link(path):
        raise SlabError("source_invalid", f"Source path '{path}' is a link.", LINK_HINT)
    if path.is_dir():
        return
    if os.path.lexists(path):
        raise SlabError(
            "source_invalid",
            f"Source path '{path}' is not a folder.",
            "Fix the source folder before sending the file.",
        )
    ensure_dir(path.parent, created)
    path.mkdir()
    created.append(path)


def move_atomic(source: Path, target: Path) -> None:
    try:
        os.replace(source, target)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        shutil.copyfile(source, temporary)
        with open(temporary, "r+b") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    source.unlink()


def remove_quiet(path: Path) -> None:
    try:
        remove_path(path)
    except OSError:
        pass


def lock_free(path: Path) -> bool:
    cm = file_lock(path)
    try:
        cm.__enter__()
    except (SlabError, OSError):
        return False
    cm.__exit__(None, None, None)
    return True


@contextmanager
def import_lock(target: Path):
    if is_link(target) or (os.path.lexists(target) and not target.is_dir()):
        raise SlabError(
            "data_path_unusable",
            f"Data path '{target}' is not usable.",
            "Check data_path in configs/device.json.",
        )
    if not os.path.lexists(target):
        yield
        return
    with file_lock(target / "import.lock"):
        yield
