from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from strategy_lab import strategies as strategy_registry
from strategy_lab.config.models import InstrumentSheet, SearchConfig, StrategyConfig
from strategy_lab.errors import SlabError
from strategy_lab.mining.planning.build import SearchPlan, build_search_plan
from trading_core.contracts.strategy import Strategy

WEEKDAYS = {
    "mon": 1,
    "tue": 2,
    "wed": 3,
    "thu": 4,
    "fri": 5,
    "sat": 6,
    "sun": 7,
}
SECTION_MODELS = (
    ("strategy", StrategyConfig),
    ("search", SearchConfig),
    ("instrument", InstrumentSheet),
)


@dataclass(frozen=True, slots=True)
class JobPlan:
    strategy: Strategy
    search: SearchConfig
    strategy_config: StrategyConfig
    sheet: InstrumentSheet
    plan: SearchPlan


@dataclass(frozen=True, slots=True)
class ConfigurationModels:
    strategy_config: StrategyConfig
    search: SearchConfig
    sheet: InstrumentSheet


def configuration_snapshot(
    strategy_model: StrategyConfig,
    search_model: SearchConfig,
    instrument_model: InstrumentSheet,
) -> dict[str, Any]:
    return {
        "strategy": strategy_model.model_dump(
            mode="json", by_alias=True, exclude_none=True
        ),
        "search": search_model.model_dump(
            mode="json", by_alias=True, exclude_none=True
        ),
        "instrument": instrument_model.model_dump(
            mode="json", by_alias=True, exclude_none=True
        ),
    }


def configuration_models(configuration: object) -> ConfigurationModels:
    if not isinstance(configuration, Mapping):
        raise _configuration_error("Stored task configuration must be an object.")
    models: dict[str, Any] = {}
    for name, model_cls in SECTION_MODELS:
        if name not in configuration:
            raise _configuration_error(
                f"Stored task configuration is missing section '{name}'."
            )
        value = configuration[name]
        if not isinstance(value, Mapping):
            raise _configuration_error(
                f"Stored task configuration section '{name}' must be an object."
            )
        try:
            models[name] = model_cls.model_validate(dict(value))
        except ValidationError as exc:
            error = exc.errors()[0]
            location = ".".join(str(part) for part in error["loc"])
            detail = f"{location}: {error['msg']}" if location else error["msg"]
            raise _configuration_error(
                f"Stored task configuration section '{name}' is invalid: {detail}."
            ) from None
    return ConfigurationModels(
        strategy_config=models["strategy"],
        search=models["search"],
        sheet=models["instrument"],
    )


def _configuration_error(message: str) -> SlabError:
    return SlabError(
        "schema_invalid",
        message,
        "Restore the database from a backup or start a new task.",
    )


def job_plan(
    configuration: dict[str, Any],
    strategy_name: str,
    instrument_name: str,
) -> JobPlan:
    models = configuration_models(configuration)
    strategy_config = models.strategy_config
    search = models.search
    sheet = models.sheet
    strategy = strategy_registry.get_strategy(strategy_name)
    labels = {
        "strategy": f"configs/strategies/{strategy_name}.json",
        "search": "configs/search.json",
        "instrument": f"configs/instruments/{instrument_name}.json",
    }

    def file_label(section: str, field: str) -> str:
        return labels[section]

    plan = build_search_plan(
        strategy_name,
        instrument_name,
        strategy,
        strategy_config,
        search,
        sheet,
        file_label,
    )
    return JobPlan(
        strategy=strategy,
        search=search,
        strategy_config=strategy_config,
        sheet=sheet,
        plan=plan,
    )


def weekdays_from_sheet(sheet: InstrumentSheet) -> tuple[int, ...]:
    days = []
    for name in sheet.trading_days:
        if name not in WEEKDAYS:
            raise ValueError(f"unknown trading day {name!r}")
        days.append(WEEKDAYS[name])
    return tuple(days)
