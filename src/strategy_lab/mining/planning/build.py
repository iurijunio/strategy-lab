from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

from strategy_lab.config.checks import INSTRUMENT_SEARCH_FIELDS
from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.genes import STOP_GENE, TARGET_GENE, WINDOW_START_GENE
from strategy_lab.mining.planning.rounds import (
    Gene,
    RemovedCombination,
    Round,
    build_rounds,
)
from strategy_lab.mining.planning.values import FLOAT_UNIT, range_values
from strategy_lab.mining.planning.windows import WindowWarning, fit_window

FileLabel = Callable[[str, str], str]


@dataclass(frozen=True, slots=True)
class SearchPlan:
    strategy: str
    instrument: str
    rounds: tuple[Round, ...]
    removed: tuple[RemovedCombination, ...]
    last_entry_time: str
    forced_close_time: str
    warnings: tuple[WindowWarning, ...]

    @property
    def total_rounds(self) -> int:
        return len(self.rounds)

    @property
    def total_combinations(self) -> int:
        return sum(item.combinations for item in self.rounds)


def _check_search_fields(sheet: Any, config_name: str, file_label: FileLabel) -> None:
    for field in INSTRUMENT_SEARCH_FIELDS:
        if getattr(sheet, field) is None:
            raise SlabError(
                "config_invalid_value",
                f"Instrument '{config_name}' is missing automatic search field "
                f"'{field}'.",
                "Add timeframes, trading_days, first_entry_time, "
                "last_entry_time, forced_close_time and stop_points to the "
                "instrument sheet.",
                file=file_label("instrument", field),
                field=field,
            )


def _check_min_weekdays(sheet: Any, search_model: Any, file_label: FileLabel) -> None:
    required = int(search_model.min_weekdays)
    days = list(sheet.trading_days)
    if required <= len(days):
        return
    file = file_label("instrument", "trading_days")
    search_file = file_label("search", "min_weekdays")
    raise SlabError(
        "config_invalid_value",
        f"Invalid value for field 'trading_days' in '{file}': fewer days than "
        f"min_weekdays {required} in '{search_file}'.",
        f"Add at least {required} trading days to the instrument sheet or lower "
        "min_weekdays in the search configuration.",
        file=file,
        field="trading_days",
    )


def _strategy_ranges(
    strategy_model: Any,
    instrument: str,
    config_name: str,
    file_label: FileLabel,
) -> dict[str, dict[str, Any]]:
    ranges = strategy_model.instruments.get(instrument)
    if ranges is None:
        raise SlabError(
            "config_invalid_value",
            f"Strategy configuration '{config_name}' has no ranges for "
            f"instrument '{instrument}'.",
            "Add ranges for this instrument to the strategy configuration.",
            file=file_label("strategy", "instruments"),
            field=f"instruments.{instrument}",
        )
    return ranges


def _check_main_parameters(
    strategy_model: Any,
    strategy_params: tuple[str, ...],
    max_split: int,
    config_name: str,
    file_label: FileLabel,
) -> None:
    if len(strategy_params) <= max_split:
        return
    main = strategy_model.main_parameters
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
        f"Strategy configuration '{config_name}' has {len(strategy_params)} "
        f"parameters, above max_split_parameters {max_split}, without exactly "
        "two valid main_parameters.",
        f"Set main_parameters to exactly two different parameters from: {names}.",
        file=file_label("strategy", "main_parameters"),
        field="main_parameters",
    )


def _stop_type_error(
    target: str,
    value: str,
    config_name: str,
    file_label: FileLabel,
    field: str,
) -> SlabError:
    return SlabError(
        "config_invalid_value",
        f"Unknown {target} type '{value}' in '{config_name}'.",
        f"Use one of the supported {target} types in the configuration.",
        file=file_label("search", field),
        field=field,
    )


def build_search_plan(
    strategy_name: str,
    instrument_name: str,
    strategy: Any,
    strategy_model: Any,
    search_model: Any,
    sheet: Any,
    file_label: FileLabel,
) -> SearchPlan:
    strategy_config_name = f"strategies/{strategy_name}"
    instrument_config_name = f"instruments/{instrument_name}"
    _check_search_fields(sheet, instrument_config_name, file_label)
    _check_min_weekdays(sheet, search_model, file_label)
    ranges = _strategy_ranges(
        strategy_model, instrument_name, strategy_config_name, file_label
    )
    param_names = tuple(param.name for param in strategy.params)
    _check_main_parameters(
        strategy_model,
        param_names,
        search_model.max_split_parameters,
        strategy_config_name,
        file_label,
    )
    fitted = fit_window(
        sheet.first_entry_time,
        sheet.last_entry_time,
        sheet.forced_close_time,
        search_model.time_step_minutes,
        last_file=file_label("instrument", "last_entry_time"),
        close_file=file_label("instrument", "forced_close_time"),
    )
    starts = fitted.window_starts
    strategy_file = file_label("strategy", "instruments")
    param_cache: dict[str, tuple[Any, ...]] = {}
    stop_cache: dict[tuple[str, str], tuple[int | float, ...]] = {}
    target_cache: dict[str, tuple[int | float, ...]] = {}

    def parameters_for(timeframe: str) -> tuple[Any, ...]:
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
                        file=file_label("instrument", "stop_points"),
                        field=f"stop_points.{slot}.step",
                    )
                )
            elif stop_type == "percent":
                stop_cache[key] = tuple(
                    range_values(
                        search_model.stop_percent,
                        FLOAT_UNIT,
                        file=file_label("search", "stop_percent"),
                        field="stop_percent.step",
                    )
                )
            else:
                raise _stop_type_error(
                    "stop", stop_type, "search", file_label, "stop_types"
                )
        return stop_cache[key]

    def target_for(target_type: str) -> tuple[int | float, ...]:
        if target_type not in target_cache:
            if target_type == "stop_multiple":
                target_cache[target_type] = tuple(
                    range_values(
                        search_model.target_multiple,
                        FLOAT_UNIT,
                        file=file_label("search", "target_multiple"),
                        field="target_multiple.step",
                    )
                )
            else:
                raise _stop_type_error(
                    "target", target_type, "search", file_label, "target_types"
                )
        return target_cache[target_type]

    def genes_for(
        timeframe: str,
        stop_type: str,
        target_type: str,
    ) -> tuple[Any, ...]:
        return parameters_for(timeframe) + (
            Gene(STOP_GENE, stop_for(timeframe, stop_type)),
            Gene(TARGET_GENE, target_for(target_type)),
            Gene(WINDOW_START_GENE, starts),
        )

    rounds, removed = build_rounds(
        tuple(sheet.timeframes),
        tuple(search_model.directions),
        tuple(search_model.stop_types),
        tuple(search_model.target_types),
        tuple(strategy_model.exit_modes),
        genes_for,
    )
    if not rounds:
        raise SlabError(
            "config_invalid_value",
            "No search round is left after applying option locks.",
            "Include at least one direction and exit mode pair allowed by the "
            "option locks.",
            file=file_label("strategy", "exit_modes"),
            field="exit_modes",
        )
    return SearchPlan(
        strategy=strategy_name,
        instrument=instrument_name,
        rounds=rounds,
        removed=removed,
        last_entry_time=fitted.last_entry_time,
        forced_close_time=fitted.forced_close_time,
        warnings=fitted.warnings,
    )
