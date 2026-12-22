from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LockRule:
    match: tuple[tuple[str, str], ...]
    requires: tuple[tuple[str, tuple[str, ...]], ...]
    reason: str


LOCK_RULES = (
    LockRule(
        match=(("exit_mode", "reverse"),),
        requires=(("direction", ("both",)),),
        reason="Exit mode 'reverse' requires direction 'both'.",
    ),
    LockRule(
        match=(("exit_mode", "own_exit"),),
        requires=(),
        reason="Exit mode 'own_exit' is outside this search stage.",
    ),
)


def matching_rule(selection: Mapping[str, str]) -> LockRule | None:
    for rule in LOCK_RULES:
        if not all(selection.get(field) == value for field, value in rule.match):
            continue
        allowed = bool(rule.requires) and all(
            selection.get(field) in values for field, values in rule.requires
        )
        if allowed:
            continue
        return rule
    return None


def lock_reason(selection: Mapping[str, str]) -> str | None:
    rule = matching_rule(selection)
    return rule.reason if rule is not None else None


def rule_fields(rule: LockRule) -> tuple[str, ...]:
    fields = {field for field, _ in rule.match}
    fields.update(field for field, _ in rule.requires)
    return tuple(sorted(fields))
