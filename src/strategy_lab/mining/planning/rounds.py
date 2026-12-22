from collections.abc import Callable, Iterable
from dataclasses import dataclass
from math import prod

from strategy_lab.mining.planning.locks import matching_rule, rule_fields

Number = int | float


@dataclass(frozen=True, slots=True)
class Gene:
    name: str
    values: tuple[Number, ...]


@dataclass(frozen=True, slots=True)
class Round:
    timeframe: str
    direction: str
    stop_type: str
    target_type: str
    exit_mode: str
    key: str
    genes: tuple[Gene, ...]
    combinations: int


@dataclass(frozen=True, slots=True)
class RemovedCombination:
    combination: tuple[tuple[str, str], ...]
    reason: str
    rounds_removed: int


GeneBuilder = Callable[[str, str, str], tuple[Gene, ...]]


def round_key(
    timeframe: str,
    direction: str,
    stop_type: str,
    target_type: str,
    exit_mode: str,
) -> str:
    return ":".join((timeframe, direction, stop_type, target_type, exit_mode))


def build_rounds(
    timeframes: Iterable[str],
    directions: Iterable[str],
    stop_types: Iterable[str],
    target_types: Iterable[str],
    exit_modes: Iterable[str],
    gene_builder: GeneBuilder,
) -> tuple[tuple[Round, ...], tuple[RemovedCombination, ...]]:
    rounds: list[Round] = []
    removed_counts: dict[tuple[str, tuple[tuple[str, str], ...]], int] = {}
    for timeframe in timeframes:
        for direction in directions:
            for stop_type in stop_types:
                for target_type in target_types:
                    for exit_mode in exit_modes:
                        selection = {
                            "timeframe": timeframe,
                            "direction": direction,
                            "stop_type": stop_type,
                            "target_type": target_type,
                            "exit_mode": exit_mode,
                        }
                        rule = matching_rule(selection)
                        if rule is not None:
                            combination = tuple(
                                (field, selection[field]) for field in rule_fields(rule)
                            )
                            group = (rule.reason, combination)
                            removed_counts[group] = removed_counts.get(group, 0) + 1
                            continue
                        genes = tuple(gene_builder(timeframe, stop_type, target_type))
                        combinations = prod(len(gene.values) for gene in genes)
                        rounds.append(
                            Round(
                                timeframe=timeframe,
                                direction=direction,
                                stop_type=stop_type,
                                target_type=target_type,
                                exit_mode=exit_mode,
                                key=round_key(
                                    timeframe,
                                    direction,
                                    stop_type,
                                    target_type,
                                    exit_mode,
                                ),
                                genes=genes,
                                combinations=combinations,
                            )
                        )
    removed = tuple(
        RemovedCombination(
            combination=combination,
            reason=reason,
            rounds_removed=count,
        )
        for (reason, combination), count in removed_counts.items()
    )
    return tuple(rounds), removed
