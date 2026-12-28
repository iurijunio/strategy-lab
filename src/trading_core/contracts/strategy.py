from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import NAME_PATTERN, ParamSpec

Number = int | float
Warmup = Callable[[Mapping[str, Number]], int]
Signal = Callable[..., object]


@dataclass(frozen=True, slots=True)
class StrategyDeclaration:
    name: str
    label: str
    params: tuple[ParamSpec, ...]
    warmup: Warmup
    own_exit: bool = False

    def __post_init__(self) -> None:
        strategy = self.name if isinstance(self.name, str) else None

        def fail(reason: str, message: str, field: str) -> None:
            raise ContractError(reason, message, strategy=strategy, field=field)

        if not isinstance(self.name, str) or NAME_PATTERN.fullmatch(self.name) is None:
            fail(
                "invalid_name",
                "must contain only lowercase letters, digits and underscore",
                "name",
            )
        if not isinstance(self.label, str) or not self.label.strip():
            fail("empty_label", "must not be empty", "label")
        if type(self.own_exit) is not bool:
            fail("invalid_own_exit", "must be a boolean", "own_exit")
        try:
            params = tuple(self.params)
        except TypeError:
            fail(
                "invalid_parameter", "params must be a sequence of ParamSpec", "params"
            )
        seen = set()
        for item in params:
            if not isinstance(item, ParamSpec):
                fail(
                    "invalid_parameter", "each parameter must be a ParamSpec", "params"
                )
            if item.kind != "signal":
                fail(
                    "exit_parameter",
                    "strategy parameters must have kind 'signal'",
                    item.name,
                )
            if item.name in seen:
                fail("duplicate_parameter", "parameter names must be unique", item.name)
            seen.add(item.name)
        if not callable(self.warmup):
            fail("invalid_warmup", "warmup must be callable", "warmup")
        object.__setattr__(self, "params", params)

    def with_signal(self, signal: Signal) -> "Strategy":
        return Strategy(
            name=self.name,
            label=self.label,
            params=self.params,
            warmup=self.warmup,
            own_exit=self.own_exit,
            signal=signal,
        )


@dataclass(frozen=True, slots=True)
class Strategy(StrategyDeclaration):
    signal: Signal = field(kw_only=True)

    def __post_init__(self) -> None:
        super().__post_init__()
        if not callable(self.signal):
            strategy = self.name if isinstance(self.name, str) else None
            raise ContractError(
                "signal_not_callable",
                "signal must be callable",
                strategy=strategy,
                field="signal",
            )
