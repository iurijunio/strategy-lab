import re
from pathlib import Path

from strategy_lab.config.names import is_valid_name
from strategy_lab.config.paths import (
    CONFIGS_DIR,
    DEFAULTS_DIR,
    factory_path,
    user_path,
)
from strategy_lab.errors import SlabError

INSTRUMENT_PREFIX = "instruments/"
_NAME = re.compile(r"[a-z0-9_]+")
_FOLDER = "instruments"


def is_instrument_config(name: str) -> bool:
    return name.startswith(INSTRUMENT_PREFIX)


def is_valid_instrument_name(name: str) -> bool:
    return is_valid_name(name)


def instrument_name(config_name: str) -> str:
    return config_name[len(INSTRUMENT_PREFIX) :]


def factory_instruments_dir(root: Path) -> Path:
    return root / DEFAULTS_DIR / _FOLDER


def user_instruments_dir(root: Path) -> Path:
    return root / CONFIGS_DIR / _FOLDER


def instrument_file_exists(root: Path, config_name: str) -> bool:
    return (
        factory_path(root, config_name).is_file()
        or user_path(root, config_name).is_file()
    )


def instrument_names(root: Path) -> list[str]:
    names: set[str] = set()
    for folder in (factory_instruments_dir(root), user_instruments_dir(root)):
        if not folder.is_dir():
            continue
        for item in folder.iterdir():
            if (
                item.is_file()
                and item.suffix == ".json"
                and is_valid_instrument_name(item.stem)
            ):
                names.add(item.stem)
    return sorted(names)


def instrument_not_found(config_name: str) -> SlabError:
    name = instrument_name(config_name)
    return SlabError(
        "instrument_not_found",
        f"Instrument '{name}' was not found.",
        f"Create 'configs/instruments/{name}.json' with every field, or restore 'configs/defaults/instruments/{name}.json' from git.",
    )
