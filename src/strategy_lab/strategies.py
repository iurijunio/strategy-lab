import importlib
import pkgutil
import re
from dataclasses import fields

import trading_core.strategies as strategies_package
from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.genes import RESERVED_GENE_NAMES
from trading_core.contracts.strategy import Strategy, StrategyDeclaration

_NAME = re.compile(r"[a-z0-9_]+")


def strategy_not_found(name: str) -> SlabError:
    label = name if isinstance(name, str) else str(name)
    return SlabError(
        "strategy_not_found",
        f"Strategy '{label}' was not found.",
        "Check the strategy name and that its module exists in trading_core.strategies.",
    )


def _checked(declaration: StrategyDeclaration) -> StrategyDeclaration:
    for param in declaration.params:
        if param.name in RESERVED_GENE_NAMES:
            raise SlabError(
                "strategy_invalid",
                f"Strategy '{declaration.name}' uses reserved parameter "
                f"name '{param.name}'.",
                f"Rename parameter '{param.name}'; "
                f"{', '.join(RESERVED_GENE_NAMES)} are reserved for "
                "search genes.",
                field=param.name,
            )
    return declaration


def _modules():
    for module_info in pkgutil.iter_modules(strategies_package.__path__):
        if module_info.name.startswith("_"):
            continue
        yield importlib.import_module(f"trading_core.strategies.{module_info.name}")


def _find(name: str):
    if not isinstance(name, str) or _NAME.fullmatch(name) is None:
        raise strategy_not_found(name)
    for module in _modules():
        candidate = getattr(module, "declaration", None)
        if isinstance(candidate, StrategyDeclaration) and candidate.name == name:
            return module, _checked(candidate)
    raise strategy_not_found(name)


def get_declaration(name: str) -> StrategyDeclaration:
    return _find(name)[1]


def list_declarations() -> tuple[StrategyDeclaration, ...]:
    found = {}
    for module in _modules():
        candidate = getattr(module, "declaration", None)
        if isinstance(candidate, StrategyDeclaration):
            checked = _checked(candidate)
            found[checked.name] = checked
    return tuple(found[name] for name in sorted(found))


def get_strategy(name: str) -> Strategy:
    module, declaration = _find(name)
    builder = getattr(module, "build_strategy", None)
    if not callable(builder):
        raise SlabError(
            "strategy_invalid",
            f"Strategy '{name}' has no callable build_strategy.",
            "Add build_strategy() to the strategy module and return the full "
            "Strategy from its declaration.",
        )
    strategy = builder()
    matches = isinstance(strategy, Strategy) and all(
        getattr(strategy, item.name) == getattr(declaration, item.name)
        for item in fields(StrategyDeclaration)
    )
    if not matches:
        raise SlabError(
            "strategy_invalid",
            f"Strategy '{name}' does not match its declaration.",
            "Build the strategy from its declaration with with_signal.",
        )
    return strategy
