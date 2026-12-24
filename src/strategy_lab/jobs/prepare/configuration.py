from dataclasses import dataclass
from pathlib import Path
from typing import Any

from strategy_lab import strategies as strategy_registry
from strategy_lab.config.models import InstrumentSheet, SearchConfig, StrategyConfig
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


@dataclass(frozen=True, slots=True)
class JobPlan:
    strategy: Strategy
    search: SearchConfig
    strategy_config: StrategyConfig
    sheet: InstrumentSheet
    plan: SearchPlan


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


def job_plan(
    configuration: dict[str, Any],
    strategy_name: str,
    instrument_name: str,
) -> JobPlan:
    strategy_config = StrategyConfig.model_validate(configuration["strategy"])
    search = SearchConfig.model_validate(configuration["search"])
    sheet = InstrumentSheet.model_validate(configuration["instrument"])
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
