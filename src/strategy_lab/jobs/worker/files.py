from pathlib import Path

from strategy_lab.platform.links import is_link


def directory_size(path: Path) -> int:
    root = Path(path)
    try:
        if not root.is_dir() or is_link(root):
            return 0
        total = 0
        pending = [root]
        while pending:
            folder = pending.pop()
            try:
                entries = list(folder.iterdir())
            except OSError:
                continue
            for item in entries:
                try:
                    if is_link(item):
                        continue
                    if item.is_dir():
                        pending.append(item)
                    elif item.is_file():
                        total += item.stat().st_size
                except OSError:
                    continue
        return total
    except OSError:
        return 0
