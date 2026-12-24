from pathlib import Path


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def remove_path(path: Path) -> None:
    target = Path(path)
    if is_link(target) or not target.is_dir():
        target.unlink()
        return
    for child in target.iterdir():
        remove_path(child)
    target.rmdir()
