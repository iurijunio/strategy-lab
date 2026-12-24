import json
import os
import tempfile
import time
from fractions import Fraction
from pathlib import Path

from strategy_lab.config.load import load_factory_model
from strategy_lab.config.models import DeviceAutoConfig
from strategy_lab.config.paths import factory_path, user_path
from strategy_lab.config.read import read_config_file
from strategy_lab.config.validate import validate_model_values, validate_user_data
from strategy_lab.errors import SlabError
from strategy_lab.platform import hardware
from strategy_lab.platform.file_lock import file_lock

AUTO_FILE = "configs/defaults/device_auto.json"
USER_FILE = "configs/device.json"
DEVICE_LOCK_FILE = Path("configs") / "instruments" / ".device.lock"
DEVICE_LOCK_CODE = "device_config_busy"
DEVICE_LOCK_HINT = (
    "Another process is creating configs/device.json; wait briefly and try again."
)
LOCK_WAIT_SECONDS = 2.0
LOCK_RETRY_SECONDS = 0.02


def load_device_auto(root: Path) -> DeviceAutoConfig:
    data = read_config_file(factory_path(root, "device_auto"), file=AUTO_FILE)
    return validate_model_values(DeviceAutoConfig, data, file=AUTO_FILE)


def device_values(root: Path) -> dict[str, int]:
    rules = load_device_auto(root)
    cores_ratio = Fraction(rules.cores_fraction)
    memory_ratio = Fraction(rules.memory_fraction)
    cores = (
        hardware.available_cores() * cores_ratio.numerator // cores_ratio.denominator
    )
    memory_bytes = (
        hardware.total_memory_bytes()
        * memory_ratio.numerator
        // memory_ratio.denominator
    )
    memory_mb = memory_bytes // hardware.BYTES_PER_MEGABYTE
    return {
        "cores": max(rules.min_cores, cores),
        "max_memory_mb": max(rules.min_memory_mb, memory_mb),
    }


def ensure_device_config(root: Path) -> bool:
    path = user_path(root, "device")
    if path.exists():
        return False
    values = device_values(root)
    factory_model = load_factory_model(root, "device")
    validate_user_data("device", factory_model, values, file=USER_FILE)
    return _create_exclusive(root, path, values)


def _create_exclusive(root: Path, path: Path, values: dict[str, int]) -> bool:
    text = json.dumps(values, indent=2, ensure_ascii=False) + "\n"
    lock_path = Path(root) / DEVICE_LOCK_FILE
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    temp_path = None
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                with file_lock(
                    lock_path,
                    code="device_config_busy",
                    hint=DEVICE_LOCK_HINT,
                ):
                    if path.exists():
                        return False
                    descriptor, temp_path = tempfile.mkstemp(
                        dir=path.parent, prefix=f".{path.stem}.", suffix=".tmp"
                    )
                    with os.fdopen(
                        descriptor, "w", encoding="utf-8", newline="\n"
                    ) as handle:
                        handle.write(text)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(temp_path, path)
                    temp_path = None
                    return True
            except SlabError as exc:
                if exc.code != DEVICE_LOCK_CODE or time.monotonic() >= deadline:
                    raise
                if path.exists():
                    return False
                time.sleep(LOCK_RETRY_SECONDS)
    except SlabError:
        raise
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "internal_error",
            f"Could not write configuration file '{USER_FILE}': {reason}.",
            "Check that the folder is writable and try again.",
            file=USER_FILE,
        ) from None
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
