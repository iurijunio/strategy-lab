import importlib
import pkgutil
import re

import trading_core.strategies as strategies_package
from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.genes import RESERVED_GENE_NAMES
from trading_core.contracts.strategy import Strategy

_NAME = re.compile(r"[a-z0-9_]+")


def strategy_not_found(name: str) -> SlabError:
    label = name if isinstance(name, str) else str(name)
    return SlabError(
        "strategy_not_found",
        f"Strategy '{label}' was not found.",
        "Check the strategy name and that its module exists in trading_core.strategies.",
    )


def get_strategy(name: str) -> Strategy:
    if not isinstance(name, str) or _NAME.fullmatch(name) is None:
        raise strategy_not_found(name)
    for module_info in pkgutil.iter_modules(strategies_package.__path__):
        if module_info.name.startswith("_"):
            continue
        module = importlib.import_module(f"trading_core.strategies.{module_info.name}")
        candidate = getattr(module, "strategy", None)
        if isinstance(candidate, Strategy) and candidate.name == name:
            for param in candidate.params:
                if param.name in RESERVED_GENE_NAMES:
                    raise SlabError(
                        "strategy_invalid",
                        f"Strategy '{candidate.name}' uses reserved parameter "
                        f"name '{param.name}'.",
                        f"Rename parameter '{param.name}'; "
                        f"{', '.join(RESERVED_GENE_NAMES)} are reserved for "
                        "search genes.",
                        field=param.name,
                    )
            return candidate
    raise strategy_not_found(name)
