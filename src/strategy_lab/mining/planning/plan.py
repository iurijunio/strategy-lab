from collections.abc import Mapping
from pathlib import Path
from typing import Any

from strategy_lab import strategies as strategy_registry
from strategy_lab.config.load import LoadedConfig
from strategy_lab.config.search_request import search_configuration
from strategy_lab.mining.planning.build import SearchPlan, build_search_plan

__all__ = ["SearchPlan", "plan_from_configuration", "plan_payload", "search_plan"]


def _config_file(loaded: LoadedConfig, field: str) -> str:
    origin = loaded.fields[field].origin if field in loaded.fields else "factory"
    prefix = "configs" if origin == "user" else "configs/defaults"
    return f"{prefix}/{loaded.name}.json"


def search_plan(
    root: Path,
    strategy_name: str,
    instrument_name: str,
    changes: Mapping[str, Any] | None = None,
) -> SearchPlan:
    loaded_by_section = search_configuration(
        root, strategy_name, instrument_name, changes
    )
    return plan_from_configuration(loaded_by_section, strategy_name, instrument_name)


def plan_from_configuration(
    loaded_by_section: Mapping[str, LoadedConfig],
    strategy_name: str,
    instrument_name: str,
) -> SearchPlan:
    strategy = strategy_registry.get_declaration(strategy_name)

    def file_label(section: str, field: str) -> str:
        return _config_file(loaded_by_section[section], field)

    return build_search_plan(
        strategy_name,
        instrument_name,
        strategy,
        loaded_by_section["strategy"].model,
        loaded_by_section["search"].model,
        loaded_by_section["instrument"].model,
        file_label,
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
        "warnings": [
            {"code": warning.code, "message": warning.message}
            for warning in plan.warnings
        ],
    }
