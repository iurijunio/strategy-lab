from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from strategy_lab import strategies as strategy_registry
from strategy_lab.config.checks import INSTRUMENT_SEARCH_FIELDS
from strategy_lab.config.load import LoadedConfig, load_config
from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.genes import STOP_GENE, TARGET_GENE, WINDOW_START_GENE
from strategy_lab.mining.planning.rounds import (
    Gene,
    RemovedCombination,
    Round,
    build_rounds,
)
from strategy_lab.mining.planning.values import FLOAT_UNIT, range_values
from strategy_lab.mining.planning.windows import window_starts


@dataclass(frozen=True, slots=True)
class SearchPlan:
    strategy: str
    instrument: str
    rounds: tuple[Round, ...]
    removed: tuple[RemovedCombination, ...]

    @property
    def total_rounds(self) -> int:
        return len(self.rounds)

    @property
    def total_combinations(self) -> int:
        return sum(item.combinations for item in self.rounds)


def _config_file(loaded: LoadedConfig, field: str) -> str:
    origin = loaded.fields[field].origin if field in loaded.fields else "factory"
    prefix = "configs" if origin == "user" else "configs/defaults"
    return f"{prefix}/{loaded.name}.json"


def _check_search_fields(
    loaded: LoadedConfig,
    model: Any,
) -> None:
    for field in INSTRUMENT_SEARCH_FIELDS:
        if getattr(model, field) is None:
            raise SlabError(
                "config_invalid_value",
                f"Instrument '{loaded.name}' is missing automatic search field "
                f"'{field}'.",
                "Add timeframes, trading_days, first_entry_time, "
                "last_entry_time, forced_close_time and stop_points to the "
                "instrument sheet.",
                file=_config_file(loaded, field),
                field=field,
            )


def _strategy_ranges(
    loaded: LoadedConfig,
    instrument: str,
) -> dict[str, dict[str, Any]]:
    ranges = loaded.model.instruments.get(instrument)
    if ranges is None:
        raise SlabError(
            "config_invalid_value",
            f"Strategy configuration '{loaded.name}' has no ranges for "
            f"instrument '{instrument}'.",
            "Add ranges for this instrument to the strategy configuration.",
            file=_config_file(loaded, "instruments"),
            field=f"instruments.{instrument}",
        )
    return ranges


def _check_main_parameters(
    loaded: LoadedConfig,
    strategy_params: tuple[str, ...],
    max_split: int,
) -> None:
    if len(strategy_params) <= max_split:
        return
    main = loaded.model.main_parameters
    valid = (
        isinstance(main, list)
        and len(main) == 2
        and len(set(main)) == 2
        and all(name in strategy_params for name in main)
    )
    if valid:
        return
    names = ", ".join(strategy_params)
    raise SlabError(
        "config_invalid_value",
        f"Strategy configuration '{loaded.name}' has {len(strategy_params)} "
        f"parameters, above max_split_parameters {max_split}, without exactly "
        "two valid main_parameters.",
        f"Set main_parameters to exactly two different parameters from: {names}.",
        file=_config_file(loaded, "main_parameters"),
        field="main_parameters",
    )


def _stop_type_error(
    target: str,
    value: str,
    loaded: LoadedConfig,
    field: str,
) -> SlabError:
    return SlabError(
        "config_invalid_value",
        f"Unknown {target} type '{value}' in '{loaded.name}'.",
        f"Use one of the supported {target} types in the configuration.",
        file=_config_file(loaded, field),
        field=field,
    )


def search_plan(
    root: Path,
    strategy_name: str,
    instrument_name: str,
) -> SearchPlan:
    strategy = strategy_registry.get_strategy(strategy_name)
    strategy_loaded = load_config(root, f"strategies/{strategy_name}")
    search_loaded = load_config(root, "search")
    instrument_loaded = load_config(root, f"instruments/{instrument_name}")
    search = search_loaded.model
    sheet = instrument_loaded.model
    strategy_model = strategy_loaded.model
    _check_search_fields(instrument_loaded, sheet)
    ranges = _strategy_ranges(strategy_loaded, instrument_name)
    param_names = tuple(param.name for param in strategy.params)
    _check_main_parameters(
        strategy_loaded,
        param_names,
        search.max_split_parameters,
    )
    instrument_file = _config_file(instrument_loaded, "last_entry_time")
    starts = tuple(
        window_starts(
            sheet.first_entry_time,
            sheet.last_entry_time,
            search.time_step_minutes,
            file=instrument_file,
            field="last_entry_time",
        )
    )
    strategy_file = _config_file(strategy_loaded, "instruments")
    param_cache: dict[str, tuple[Gene, ...]] = {}
    stop_cache: dict[tuple[str, str], tuple[int | float, ...]] = {}
    target_cache: dict[str, tuple[int | float, ...]] = {}

    def parameters_for(timeframe: str) -> tuple[Gene, ...]:
        if timeframe not in param_cache:
            genes = []
            for param in strategy.params:
                slots = ranges[param.name]
                slot = timeframe if timeframe in slots else "default"
                item = slots[slot]
                unit = Decimal(1) if param.type == "int" else FLOAT_UNIT
                path = f"instruments.{instrument_name}.{param.name}.{slot}"
                values = range_values(
                    item,
                    unit,
                    file=strategy_file,
                    field=f"{path}.step",
                )
                genes.append(Gene(param.name, tuple(values)))
            param_cache[timeframe] = tuple(genes)
        return param_cache[timeframe]

    def stop_for(timeframe: str, stop_type: str) -> tuple[int | float, ...]:
        key = (timeframe, stop_type)
        if key not in stop_cache:
            if stop_type == "points":
                slots = sheet.stop_points
                slot = timeframe if timeframe in slots else "default"
                slot_item = slots[slot]
                stop_cache[key] = tuple(
                    range_values(
                        slot_item,
                        Decimal(str(sheet.tick_size)),
                        file=_config_file(instrument_loaded, "stop_points"),
                        field=f"stop_points.{slot}.step",
                    )
                )
            elif stop_type == "percent":
                stop_cache[key] = tuple(
                    range_values(
                        search.stop_percent,
                        FLOAT_UNIT,
                        file=_config_file(search_loaded, "stop_percent"),
                        field="stop_percent.step",
                    )
                )
            else:
                raise _stop_type_error("stop", stop_type, search_loaded, "stop_types")
        return stop_cache[key]

    def target_for(target_type: str) -> tuple[int | float, ...]:
        if target_type not in target_cache:
            if target_type == "stop_multiple":
                target_cache[target_type] = tuple(
                    range_values(
                        search.target_multiple,
                        FLOAT_UNIT,
                        file=_config_file(search_loaded, "target_multiple"),
                        field="target_multiple.step",
                    )
                )
            else:
                raise _stop_type_error(
                    "target", target_type, search_loaded, "target_types"
                )
        return target_cache[target_type]

    def genes_for(
        timeframe: str,
        stop_type: str,
        target_type: str,
    ) -> tuple[Gene, ...]:
        return parameters_for(timeframe) + (
            Gene(STOP_GENE, stop_for(timeframe, stop_type)),
            Gene(TARGET_GENE, target_for(target_type)),
            Gene(WINDOW_START_GENE, starts),
        )

    rounds, removed = build_rounds(
        tuple(sheet.timeframes),
        tuple(search.directions),
        tuple(search.stop_types),
        tuple(search.target_types),
        tuple(strategy_model.exit_modes),
        genes_for,
    )
    if not rounds:
        raise SlabError(
            "config_invalid_value",
            "No search round is left after applying option locks.",
            "Include at least one direction and exit mode pair allowed by the "
            "option locks.",
            file=_config_file(strategy_loaded, "exit_modes"),
            field="exit_modes",
        )
    return SearchPlan(
        strategy=strategy_name,
        instrument=instrument_name,
        rounds=rounds,
        removed=removed,
    )


def plan_payload(plan: SearchPlan) -> dict[str, Any]:
    return {
        "strategy": plan.strategy,
        "instrument": plan.instrument,
        "total_rounds": plan.total_rounds,
        "total_combinations": plan.total_combinations,
        "rounds": [
            {
                "key": item.key,
                "timeframe": item.timeframe,
                "direction": item.direction,
                "stop_type": item.stop_type,
                "target_type": item.target_type,
                "exit_mode": item.exit_mode,
                "options": {gene.name: list(gene.values) for gene in item.genes},
                "combinations": item.combinations,
            }
            for item in plan.rounds
        ],
        "removed": [
            {
                "combination": dict(item.combination),
                "reason": item.reason,
                "rounds_removed": item.rounds_removed,
            }
            for item in plan.removed
        ],
    }
