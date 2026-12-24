import os
from pathlib import Path


def directory_size(path: Path) -> int:
    root = Path(path)
    if not root.is_dir():
        return 0
    total = 0
    try:
        for folder, _, names in os.walk(root, followlinks=False):
            for name in names:
                item = Path(folder) / name
                try:
                    if item.is_symlink():
                        continue
                    total += item.stat().st_size
                except OSError:
                    continue
    except OSError:
        return total
    return total
