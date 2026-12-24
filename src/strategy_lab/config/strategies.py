from pathlib import Path

from strategy_lab.config.names import is_valid_name
from strategy_lab.config.paths import CONFIGS_DIR, DEFAULTS_DIR, factory_path, user_path

STRATEGY_PREFIX = "strategies/"
_FOLDER = "strategies"


def is_strategy_config(name: str) -> bool:
    return name.startswith(STRATEGY_PREFIX)


def strategy_name(config_name: str) -> str:
    return config_name[len(STRATEGY_PREFIX) :]


def strategy_config_name(name: str) -> str:
    return f"{STRATEGY_PREFIX}{name}"


def is_valid_strategy_name(name: str) -> bool:
    return is_valid_name(name)


def factory_strategies_dir(root: Path) -> Path:
    return root / DEFAULTS_DIR / _FOLDER


def user_strategies_dir(root: Path) -> Path:
    return root / CONFIGS_DIR / _FOLDER


def strategy_config_file_exists(root: Path, config_name: str) -> bool:
    return (
        factory_path(root, config_name).is_file()
        or user_path(root, config_name).is_file()
    )


def strategy_config_names(root: Path) -> list[str]:
    names: set[str] = set()
    for folder in (factory_strategies_dir(root), user_strategies_dir(root)):
        if not folder.is_dir():
            continue
        for item in folder.iterdir():
            if (
                item.is_file()
                and item.suffix == ".json"
                and is_valid_strategy_name(item.stem)
            ):
                names.add(item.stem)
    return sorted(names)
