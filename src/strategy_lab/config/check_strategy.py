from strategy_lab import strategies as strategy_registry
from strategy_lab.config.check_ranges import check_range, invalid, is_timeframe
from strategy_lab.config.names import is_valid_name
from strategy_lab.config.strategies import strategy_name

_EXIT_MODES = ("opposite_signal", "no_signal_exit", "reverse")


def check_strategy(model: object, config_name: str, file: str) -> None:
    strategy = strategy_registry.get_declaration(strategy_name(config_name))
    if not model.exit_modes:
        invalid(
            file,
            "exit_modes",
            f"Field 'exit_modes' must not be empty in '{file}'.",
            "Add at least one exit mode.",
        )
    seen = set()
    for mode in model.exit_modes:
        if mode == "own_exit":
            if not strategy.own_exit:
                invalid(
                    file,
                    "exit_modes",
                    "Exit mode 'own_exit' requires a strategy that declares it.",
                    "Remove 'own_exit' from 'exit_modes' or use a strategy with own_exit.",
                )
        elif mode not in _EXIT_MODES:
            invalid(
                file,
                "exit_modes",
                f"Unknown exit mode '{mode}' in '{file}'.",
                f"Allowed values: {', '.join(_EXIT_MODES)}.",
            )
        if mode in seen:
            invalid(
                file,
                "exit_modes",
                f"Exit mode '{mode}' appears more than once in '{file}'.",
                "Keep each exit mode once.",
            )
        seen.add(mode)
    if not model.instruments:
        invalid(
            file,
            "instruments",
            f"Field 'instruments' must not be empty in '{file}'.",
            "Add at least one instrument entry with every strategy parameter.",
        )
    for asset in model.instruments:
        if not is_valid_name(asset):
            invalid(
                file,
                f"instruments.{asset}",
                f"Invalid instrument name '{asset}' in '{file}'.",
                "Use lowercase letters, digits and underscore.",
            )
    params = {param.name: param for param in strategy.params}
    for asset, param_map in model.instruments.items():
        for param in strategy.params:
            if param.name not in param_map:
                invalid(
                    file,
                    f"instruments.{asset}.{param.name}",
                    f"Missing parameter '{param.name}' for instrument '{asset}' in '{file}'.",
                    f"Add every strategy parameter: {', '.join(params)}.",
                )
        for param_name in param_map:
            if param_name not in params:
                invalid(
                    file,
                    f"instruments.{asset}.{param_name}",
                    f"Unknown parameter '{param_name}' for instrument '{asset}' in '{file}'.",
                    f"Allowed parameters: {', '.join(params)}.",
                )
        for param_name, slots in param_map.items():
            param = params[param_name]
            if "default" not in slots:
                invalid(
                    file,
                    f"instruments.{asset}.{param_name}.default",
                    f"Missing default range for parameter '{param_name}' on instrument '{asset}' in '{file}'.",
                    "Add a default range with from, to and step.",
                )
            for slot, item in slots.items():
                path = f"instruments.{asset}.{param_name}.{slot}"
                if slot != "default" and not is_timeframe(slot):
                    invalid(
                        file,
                        path,
                        f"Invalid timeframe '{slot}' in '{file}'.",
                        "Use M followed by minutes from 1 to 1440.",
                    )
                check_range(
                    item,
                    path,
                    file,
                    param_type=param.type,
                    minimum=param.min,
                    maximum=param.max,
                )
    if model.main_parameters is not None:
        seen_main = set()
        for name in model.main_parameters:
            if name not in params:
                invalid(
                    file,
                    "main_parameters",
                    f"Unknown parameter '{name}' in 'main_parameters' in '{file}'.",
                    f"Allowed parameters: {', '.join(params)}.",
                )
            if name in seen_main:
                invalid(
                    file,
                    "main_parameters",
                    f"Parameter '{name}' appears more than once in 'main_parameters'.",
                    "Keep each parameter once.",
                )
            seen_main.add(name)
