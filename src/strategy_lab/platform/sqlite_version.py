import sqlite3

from strategy_lab.errors import SlabError

MINIMUM_VERSION = (3, 51, 3)
PATCH_LINES = {(3, 44): 6, (3, 50): 7}


def is_supported_sqlite(version: tuple[int, int, int]) -> bool:
    if version >= MINIMUM_VERSION:
        return True
    minimum_patch = PATCH_LINES.get(version[:2])
    return minimum_patch is not None and version[2] >= minimum_patch


def check_sqlite_version(
    version: tuple[int, int, int] = sqlite3.sqlite_version_info,
) -> None:
    if is_supported_sqlite(version):
        return
    found = ".".join(str(part) for part in version)
    raise SlabError(
        "sqlite_unsupported",
        f"SQLite {found} is not supported",
        "Run `uv sync` to install the bundled Python with a supported SQLite.",
    )
