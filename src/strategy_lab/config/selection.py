from strategy_lab.config.instruments import (
    instrument_name,
    is_instrument_config,
    is_valid_instrument_name,
)
from strategy_lab.config.models import CONFIG_MODELS, InstrumentSheet, StrategyConfig
from strategy_lab.config.strategies import (
    is_strategy_config,
    is_valid_strategy_name,
    strategy_name,
)
from strategy_lab.errors import SlabError
from strategy_lab import strategies as strategy_registry


def model_for(name: str):
    if is_instrument_config(name):
        if is_valid_instrument_name(instrument_name(name)):
            return InstrumentSheet
        raise _unknown_config(name)
    if is_strategy_config(name):
        strategy = strategy_name(name)
        if not is_valid_strategy_name(strategy):
            raise _unknown_config(name)
        strategy_registry.get_declaration(strategy)
        return StrategyConfig
    model_cls = CONFIG_MODELS.get(name)
    if model_cls is None:
        raise _unknown_config(name)
    return model_cls


def _unknown_config(name: str) -> SlabError:
    return SlabError(
        "config_not_found",
        f"Unknown configuration '{name}'.",
        f"Available configurations: {', '.join(CONFIG_MODELS)}, instruments/<name>, strategies/<name>; names use lowercase letters, digits and '_'.",
    )
