from pathlib import Path
from typing import Any

from strategy_lab import strategies as strategy_registry
from strategy_lab.config.load import LoadedConfig, load_config
from strategy_lab.mining.planning.build import SearchPlan, build_search_plan

__all__ = ["SearchPlan", "plan_payload", "search_plan"]


def _config_file(loaded: LoadedConfig, field: str) -> str:
    origin = loaded.fields[field].origin if field in loaded.fields else "factory"
    prefix = "configs" if origin == "user" else "configs/defaults"
    return f"{prefix}/{loaded.name}.json"


def search_plan(
    root: Path,
    strategy_name: str,
    instrument_name: str,
) -> SearchPlan:
    strategy = strategy_registry.get_declaration(strategy_name)
    strategy_loaded = load_config(root, f"strategies/{strategy_name}")
    search_loaded = load_config(root, "search")
    instrument_loaded = load_config(root, f"instruments/{instrument_name}")
    loaded_by_section = {
        "strategy": strategy_loaded,
        "search": search_loaded,
        "instrument": instrument_loaded,
    }

    def file_label(section: str, field: str) -> str:
        return _config_file(loaded_by_section[section], field)

    return build_search_plan(
        strategy_name,
        instrument_name,
        strategy,
        strategy_loaded.model,
        search_loaded.model,
        instrument_loaded.model,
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
