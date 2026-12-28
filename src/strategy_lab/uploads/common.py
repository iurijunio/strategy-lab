import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from strategy_lab.config.instruments import (
    instrument_not_found,
    is_valid_instrument_name,
)
from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.platform.data_path import prepare_data_path
from strategy_lab.platform.file_lock import file_lock
from strategy_lab.uploads.constants import (
    MAX_UPLOAD_BYTES,
    PARQUET_SUFFIX,
    TEMP_PREFIX,
)
from strategy_lab.uploads.layout import (
    data_path,
    lock_free,
    remove_quiet,
    source_path,
)

_NAME = re.compile(r"[a-z0-9_-]{1,64}")


@dataclass
class UploadSession:
    root: Path
    instrument_name: str
    instrument: Any
    file_name: str
    data_path: Path
    source_path: Path
    temp_dir: Path
    lock_cm: Any
    created_data_path: bool = False

    @property
    def raw_path(self) -> Path:
        return self.temp_dir / "body.parquet"

    @property
    def folder(self) -> Path:
        return self.source_path / self.instrument.source_folder


def normalize_name(value: object) -> str:
    if not isinstance(value, str):
        raise _usage_name(value)
    text = drop_suffix(value)
    if _NAME.fullmatch(text) is None:
        raise _usage_name(value)
    return text


def require_instrument(root: Path, name: object) -> Any:
    if not isinstance(name, str) or not is_valid_instrument_name(name):
        raise instrument_not_found(f"instruments/{name}")
    return load_config(Path(root), f"instruments/{name}").model


def file_too_large() -> SlabError:
    return SlabError(
        "file_too_large",
        f"Upload exceeds the limit of {MAX_UPLOAD_BYTES} bytes.",
        "Send a smaller Parquet file.",
    )


def file_not_found(name: object) -> SlabError:
    return SlabError(
        "file_not_found",
        f"Uploaded file '{safe_text(name)}' was not found for this instrument.",
        "List the uploaded files and use one of their names.",
    )


def file_exists(name: str) -> SlabError:
    return SlabError(
        "file_exists",
        f"Uploaded file '{name}' already exists for this instrument.",
        "Delete the existing file first or send it with another name.",
    )


def begin_upload(root: Path, instrument_name: str, file_name: str) -> UploadSession:
    instrument = require_instrument(root, instrument_name)
    target_data = data_path(root)
    if _bad_data_path(target_data):
        raise _data_path_error(target_data)
    existed = os.path.lexists(target_data)
    target_data = prepare_data_path(target_data)
    target_source = source_path(root)
    cleanup_temp_dirs(target_data)
    temp_dir = target_data / f"{TEMP_PREFIX}{uuid4().hex}"
    temp_dir.mkdir()
    lock_cm = file_lock(temp_dir / ".lock")
    try:
        lock_cm.__enter__()
    except BaseException:
        remove_quiet(temp_dir)
        raise
    return UploadSession(
        root=Path(root),
        instrument_name=instrument_name,
        instrument=instrument,
        file_name=file_name,
        data_path=target_data,
        source_path=target_source,
        temp_dir=temp_dir,
        lock_cm=lock_cm,
        created_data_path=not existed,
    )


def close_upload(session: UploadSession) -> None:
    cm = session.lock_cm
    session.lock_cm = None
    if cm is not None:
        try:
            cm.__exit__(None, None, None)
        except Exception:
            pass
    remove_quiet(session.temp_dir)
    if session.created_data_path:
        try:
            session.data_path.rmdir()
        except OSError:
            pass


def cleanup_temp_dirs(data_path: Path) -> None:
    from strategy_lab.platform.links import is_link

    if not data_path.is_dir() or is_link(data_path):
        return
    for path in data_path.glob(f"{TEMP_PREFIX}*"):
        if is_link(path) or not path.is_dir():
            remove_quiet(path)
            continue
        lock_path = path / ".lock"
        if lock_path.is_file() and not lock_free(lock_path):
            continue
        remove_quiet(path)


def drop_suffix(value: str) -> str:
    if value.endswith(PARQUET_SUFFIX):
        return value[: -len(PARQUET_SUFFIX)]
    return value


def delete_name(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = drop_suffix(value)
    return text if _NAME.fullmatch(text) is not None else None


def safe_text(value: object) -> str:
    try:
        text = value if isinstance(value, str) else str(value)
        return text.encode("utf-8", "backslashreplace").decode("utf-8")[:64]
    except Exception:
        return "<invalid>"


def _bad_data_path(path: Path) -> bool:
    from strategy_lab.platform.links import is_link

    return is_link(path) or (os.path.lexists(path) and not path.is_dir())


def _usage_name(value: object) -> SlabError:
    return SlabError(
        "usage_error",
        f"Invalid file name '{safe_text(value)}'.",
        "Use lowercase letters, digits, underscore and hyphen, up to 64 "
        "characters, without extension.",
        field="name",
    )


def _data_path_error(path: Path) -> SlabError:
    return SlabError(
        "data_path_unusable",
        f"Data path '{path}' is not usable.",
        "Check data_path in configs/device.json.",
    )
