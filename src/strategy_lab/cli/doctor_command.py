import platform
import sqlite3
from argparse import Namespace
from pathlib import Path
from typing import Any

from strategy_lab.config.device_create import ensure_device_config
from strategy_lab.config.load import LoadedConfig, load_config
from strategy_lab.platform import hardware
from strategy_lab.platform.data_path import prepare_data_path, resolve_data_path
from strategy_lab.platform.sqlite_version import check_sqlite_version
from strategy_lab.platform.wal_check import check_wal


def run_doctor(args: Namespace, root: Path) -> dict[str, Any]:
    check_sqlite_version()
    created = ensure_device_config(root)
    loaded = load_config(root, "device")
    data_path = loaded.fields["data_path"].value
    prepared = prepare_data_path(resolve_data_path(root.absolute(), data_path))
    check_wal(prepared)
    return {
        "status": "ok",
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "data_path": str(prepared.resolve()),
        "wal": "ok",
        "available_cores": hardware.available_cores(),
        "total_memory_mb": (
            hardware.total_memory_bytes() // hardware.BYTES_PER_MEGABYTE
        ),
        "device_created": created,
        "device": _device_values(loaded),
    }


def _device_values(loaded: LoadedConfig) -> dict[str, dict[str, Any]]:
    return {
        field: {"value": entry.value, "origin": entry.origin}
        for field, entry in loaded.fields.items()
    }
