import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from strategy_lab.config.paths import user_path
from strategy_lab.config.read import read_config_file
from strategy_lab.errors import SlabError


def read_user(root: Path, name: str, file: str) -> dict[str, Any]:
    return read_config_file(user_path(root, name), file=file, missing_ok=True) or {}


def atomic_write(path: Path, data: Mapping[str, Any], *, file: str) -> None:
    text = json.dumps(dict(data), indent=2, ensure_ascii=False) + "\n"
    temp_path: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_path = tempfile.mkstemp(
            dir=path.parent,
            prefix=f".{path.stem}.",
            suffix=".tmp",
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "internal_error",
            f"Could not write configuration file '{file}': {reason}.",
            "Check that the folder is writable and try again.",
            file=file,
        ) from None
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def delete_file(path: Path, *, file: str) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "internal_error",
            f"Could not delete configuration file '{file}': {reason}.",
            "Check that the folder is writable and the file is not in use, then try again.",
            file=file,
        ) from None
