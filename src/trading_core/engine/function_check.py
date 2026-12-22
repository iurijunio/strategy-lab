import inspect
import re

from numba.core import types
from numba.core.caching import NullCache
from numba.core.ccallback import CFunc
from numba.core.dispatcher import Dispatcher
from numba.core.typing.templates import Signature

from trading_core.contracts.errors import ContractError
from trading_core.contracts.strategy import Strategy
from trading_core.engine.function_walk import reachable

NUMBA_VERSION = "0.68.1"
_ARRAY = types.Array(types.int64, 1, "C", readonly=True)
_PARAM_TYPES = {"int": types.int64, "float": types.float64}
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_GIL_ENSURE = "call void @numba_gil_ensure"


def check_signal(strategy: Strategy) -> None:
    signal = strategy.signal
    if not isinstance(signal, Dispatcher):
        _fail(
            strategy,
            "not_numba",
            "signal is not a Numba compiled function; decorate it with @njit(nogil=True)",
        )
    _check_root_options(strategy, signal)
    expected = _expected_types(strategy)
    _check_arguments(strategy, signal, len(expected))
    reachable_dispatchers, callbacks = reachable(signal)
    for called in reachable_dispatchers[1:]:
        _check_called_options(strategy, called)
    signature = Signature(None, expected, None)
    try:
        result = signal.get_compile_result(signature)
    except Exception as exc:
        _fail(
            strategy,
            "compile_failed",
            f"signal does not compile for its argument types: {_short_error(exc)}; use only arrays and numbers supported by nopython",
        )
    _check_root_result(strategy, signal, result, expected)
    _check_return(strategy, result)
    for called in reachable_dispatchers[1:]:
        _check_called_result(strategy, called, callbacks)
    if _returns_to_python(strategy, signal, result):
        _fail(
            strategy,
            "called_python_callback",
            f"signal returns to Python inside its compiled code{_callback_suffix(callbacks)}; replace callbacks with @njit(nogil=True) functions",
        )


def _expected_types(strategy: Strategy) -> tuple[object, ...]:
    args = [_ARRAY] * 5 + [types.int64, types.int64]
    args.extend(_PARAM_TYPES[param.type] for param in strategy.params)
    return tuple(args)


def _check_root_options(strategy: Strategy, signal: Dispatcher) -> None:
    if _cache_enabled(signal):
        _fail(
            strategy,
            "cache_enabled",
            "Numba disk cache is disabled in this stage; remove cache=True from the signal",
        )
    options = signal.targetoptions
    if not options.get("nopython"):
        _fail(
            strategy,
            "missing_nopython",
            "signal is not compiled in nopython mode; use @njit(nogil=True) and remove forceobj",
        )
    if not options.get("nogil"):
        _fail(
            strategy,
            "missing_nogil",
            "signal must release the GIL so it can run in several threads; use @njit(nogil=True)",
        )
    if _parallel_enabled(options.get("parallel")):
        _fail(
            strategy,
            "parallel_enabled",
            "signal must not use parallel; remove parallel=... so several jobs can share the process",
        )
    if _fastmath_enabled(options.get("fastmath")):
        _fail(
            strategy,
            "fastmath_enabled",
            "signal must not use fastmath because results can change between devices; remove fastmath=...",
        )


def _check_called_options(strategy: Strategy, called: Dispatcher) -> None:
    name = _name(called)
    if _cache_enabled(called):
        _fail(
            strategy,
            "called_cache_enabled",
            f"called function '{name}' enables Numba disk cache, which is disabled in this stage; remove cache=True from '{name}'",
        )
    options = called.targetoptions
    if not options.get("nopython"):
        _fail(
            strategy,
            "called_object_mode",
            f"called function '{name}' is not compiled in nopython mode; compile '{name}' with @njit(nogil=True) and remove forceobj or objmode",
        )
    if _parallel_enabled(options.get("parallel")):
        _fail(
            strategy,
            "called_parallel",
            f"called function '{name}' must not use parallel; remove parallel=... from '{name}'",
        )
    if _fastmath_enabled(options.get("fastmath")):
        _fail(
            strategy,
            "called_fastmath",
            f"called function '{name}' must not use fastmath; remove fastmath=... from '{name}'",
        )


def _check_arguments(strategy: Strategy, signal: Dispatcher, expected: int) -> None:
    try:
        actual = len(inspect.signature(signal.py_func).parameters)
    except (TypeError, ValueError):
        actual = None
    if actual != expected:
        _fail(
            strategy,
            "wrong_arguments",
            f"signal takes {actual} arguments but must take {expected} (open, high, low, close, volume, tick, point plus one per parameter); fix the function signature",
        )


def _check_root_result(
    strategy: Strategy, signal: Dispatcher, result: object, expected: tuple[object, ...]
) -> None:
    nopython = any(tuple(item.args) == expected for item in signal.nopython_signatures)
    if (
        getattr(result, "objectmode", False)
        or getattr(result, "lifted", ())
        or not nopython
    ):
        _fail(
            strategy,
            "missing_nopython",
            "signal compiled with object mode or a lifted block instead of pure nopython; remove forceobj and objmode and use @njit(nogil=True)",
        )


def _check_return(strategy: Strategy, result: object) -> None:
    count = 4 if strategy.own_exit else 2
    return_type = result.signature.return_type
    if not isinstance(return_type, types.BaseTuple) or len(return_type.types) != count:
        _fail(
            strategy,
            "wrong_return",
            f"signal must return a tuple of {count} boolean 1-D arrays (long, short{', long exit, short exit' if strategy.own_exit else ''}); fix the return value",
        )
    for item in return_type.types:
        if (
            not isinstance(item, types.Array)
            or item.ndim != 1
            or item.dtype != types.boolean
        ):
            _fail(
                strategy,
                "wrong_return",
                f"signal must return a tuple of {count} boolean 1-D arrays; each entry must be a boolean 1-D array",
            )


def _check_called_result(
    strategy: Strategy, called: Dispatcher, callbacks: list[CFunc]
) -> None:
    name = _name(called)
    for result in list(called.overloads.values()):
        if getattr(result, "objectmode", False) or getattr(result, "lifted", ()):
            _fail(
                strategy,
                "called_object_mode",
                f"called function '{name}' uses Python object mode or a lifted block; remove objmode from '{name}' and compile it with @njit(nogil=True)",
            )
        if _returns_to_python(strategy, called, result):
            _fail(
                strategy,
                "called_python_callback",
                f"called function '{name}' returns to Python{_callback_suffix(callbacks)}; replace callbacks with @njit(nogil=True) functions",
            )


def _returns_to_python(strategy: Strategy, signal: Dispatcher, result: object) -> bool:
    symbol = result.fndesc.llvm_func_name
    try:
        ir = signal.inspect_llvm(tuple(result.signature.args))
    except Exception:
        ir = ""
    inside = False
    for line in ir.splitlines():
        if line.startswith("define ") and f"@{symbol}(" in line:
            inside = True
            continue
        if inside:
            if line.startswith("}"):
                return False
            if _GIL_ENSURE in line:
                return True
    _fail(
        strategy,
        "check_unavailable",
        f"compiled code of '{_name(signal)}' cannot be inspected, so it cannot be proven safe for threads; check that Numba {NUMBA_VERSION} is installed",
    )


def _cache_enabled(signal: Dispatcher) -> bool:
    return not isinstance(signal._cache, NullCache)


def _parallel_enabled(value: object) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, dict):
        return True
    enabled = getattr(value, "enabled", None)
    return bool(enabled) if enabled is not None else bool(value)


def _fastmath_enabled(value: object) -> bool:
    if value is None or value is False:
        return False
    if value is True:
        return True
    flags = getattr(value, "flags", value)
    if isinstance(flags, dict):
        return any(flags.values())
    return bool(flags)


def _name(value: object) -> str:
    func = getattr(value, "py_func", value)
    return getattr(func, "__name__", type(value).__name__)


def _callback_suffix(callbacks: list[CFunc]) -> str:
    if not callbacks:
        return ""
    return f" through Python callback '{_name(callbacks[0])}'"


def _short_error(exc: Exception) -> str:
    text = _ANSI.sub("", str(exc))
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    joined = "; ".join(lines[:2]) if lines else type(exc).__name__
    return joined[:220]


def _fail(strategy: Strategy, reason: str, message: str) -> None:
    raise ContractError(reason, message, strategy=strategy.name, field="signal")
