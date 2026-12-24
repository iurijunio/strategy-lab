import hashlib
import importlib.metadata
from collections.abc import Mapping
from pathlib import Path

DEPENDENCIES = ("numpy", "numba", "ribs")
SRC_ROOT = Path(__file__).resolve().parents[3]


def code_signature(
    src_root: Path | None = None,
    *,
    versions: Mapping[str, str] | None = None,
) -> str:
    root = SRC_ROOT if src_root is None else Path(src_root)
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(root).as_posix()
        content = path.read_bytes().replace(b"\r\n", b"\n")
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(content)).encode("ascii"))
        digest.update(b"\0")
        digest.update(content)
        digest.update(b"\0")
    for name in DEPENDENCIES:
        version = (
            versions[name] if versions is not None else importlib.metadata.version(name)
        )
        digest.update(f"{name}=={version}\0".encode("utf-8"))
    return digest.hexdigest()
