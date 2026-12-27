from pathlib import Path
from typing import Any

from strategy_lab.config.load import LoadedConfig, load_config
from strategy_lab.platform import hardware
from strategy_lab.platform.data_path import check_data_path, resolve_data_path


def device_values(loaded: LoadedConfig) -> dict[str, dict[str, Any]]:
    return {
        field: {"value": entry.value, "origin": entry.origin}
        for field, entry in loaded.fields.items()
    }


def device_summary(root: Path) -> dict[str, Any]:
    loaded = load_config(root, "device")
    data_path = loaded.fields["data_path"].value
    checked = check_data_path(resolve_data_path(root.absolute(), data_path))
    return {
        "data_path": str(checked.resolve()),
        "available_cores": hardware.available_cores(),
        "total_memory_mb": (
            hardware.total_memory_bytes() // hardware.BYTES_PER_MEGABYTE
        ),
        "device": device_values(loaded),
    }
