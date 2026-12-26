from fractions import Fraction
from pathlib import Path

from strategy_lab.config.files import atomic_write
from strategy_lab.config.load import load_factory_model
from strategy_lab.config.lock import LOCK_FILE as DEVICE_LOCK_FILE
from strategy_lab.config.lock import config_lock
from strategy_lab.config.models import DeviceAutoConfig
from strategy_lab.config.paths import factory_path, user_path
from strategy_lab.config.read import read_config_file
from strategy_lab.config.validate import validate_model_values, validate_user_data
from strategy_lab.errors import SlabError
from strategy_lab.platform import hardware

AUTO_FILE = "configs/defaults/device_auto.json"
USER_FILE = "configs/device.json"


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
    return _create_exclusive(root, user_path(root, "device"))


def _create_exclusive(root: Path, path: Path) -> bool:
    try:
        with config_lock(root):
            if path.exists():
                return False
            values = device_values(root)
            factory_model = load_factory_model(root, "device")
            validate_user_data("device", factory_model, values, file=USER_FILE)
            atomic_write(path, values, file=USER_FILE)
            return True
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise SlabError(
            "internal_error",
            f"Could not write configuration file '{USER_FILE}': {reason}.",
            "Check that the folder is writable and try again.",
            file=USER_FILE,
        ) from None
