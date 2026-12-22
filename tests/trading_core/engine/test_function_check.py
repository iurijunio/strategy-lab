import importlib.util
import sys
from types import ModuleType
import numba
import numpy as np
import pytest
from numba import cfunc, jit, njit, objmode
from numba.core import types
from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy
from trading_core.engine.function_check import NUMBA_VERSION, check_signal


def spec(name="period", type="int"):
    if type == "float":
        return ParamSpec(
            name=name,
            label="Período",
            kind="signal",
            type="float",
            min=0.5,
            max=10.5,
            default=1.5,
            step=0.5,
            step_mode="fixed",
        )
    return ParamSpec(
        name=name,
        label="Período",
        kind="signal",
        type="int",
        min=1,
        max=100,
        default=10,
        step=1,
        step_mode="fixed",
    )


def make_strategy(signal, own_exit=False, params=None):
    chosen = tuple(params) if params is not None else (spec(),)
    return Strategy(
        name="sample_signal",
        label="Sinal de amostra",
        params=chosen,
        warmup=lambda values: 1,
        signal=signal,
        own_exit=own_exit,
    )


def expect_refusal(strategy, reason, contains=()):
    with pytest.raises(ContractError) as exc:
        check_signal(strategy)
    error = exc.value
    assert error.reason == reason
    assert error.strategy == strategy.name
    assert error.field == "signal"
    text = str(error)
    assert f"strategy '{strategy.name}'" in text
    for item in contains:
        assert item in text
    return error


def base_signal(open, high, low, close, volume, tick, point, period):
    return (open > high), (open < low)


def base_helper(open):
    return open > 0


good_signal = njit(nogil=True)(base_signal)
parallel_signal = njit(nogil=True, parallel=True)(base_signal)
fastmath_signal = njit(nogil=True, fastmath=True)(base_signal)
missing_nogil_signal = njit(base_signal)
plain_signal = base_signal
forceobj_signal = jit(forceobj=True)(base_signal)
bad_parallel = njit(nogil=True, parallel=True)(base_helper)
bad_fastmath = njit(nogil=True, fastmath={"nsz"})(base_helper)
helper_without_nogil = njit(base_helper)


@njit(nogil=True)
def good_exit_signal(open, high, low, close, volume, tick, point, period):
    return (open > high), (open < low), (open > close), (open < close)


@njit(nogil=True)
def good_float_signal(open, high, low, close, volume, tick, point, ratio):
    return (open > high), (open < low)


@njit(nogil=True)
def alloc_raise_signal(open, high, low, close, volume, tick, point, period):
    out = (open > high).copy()
    if period < 0:
        raise ValueError("period must not be negative")
    return out, (open < low)


@njit(nogil=True)
def signal_calls_no_nogil(open, high, low, close, volume, tick, point, period):
    return helper_without_nogil(open), (open < low)


@njit(nogil=True)
def objmode_signal(open, high, low, close, volume, tick, point, period):
    with objmode():
        extra = len([1, 2, 3])
    return (open > high), (open < low)


@njit(nogil=True)
def bad_objmode(open):
    with objmode():
        extra = len([1, 2, 3])
    return open > 0


@njit(nogil=True)
def compile_fail_signal(open, high, low, close, volume, tick, point, period):
    return (open.tolist(), open)


@njit(nogil=True)
def short_signal(open, high, low, close, volume, tick, point):
    return (open > high), (open < low)


@njit(nogil=True)
def one_array_signal(open, high, low, close, volume, tick, point, period):
    return open > high


@njit(nogil=True)
def wrong_dtype_signal(open, high, low, close, volume, tick, point, period):
    return open, high


@cfunc(types.int64(types.int64))
def bad_callback(x):
    return x + 1


def signal_from(helper):
    @njit(nogil=True)
    def signal(open, high, low, close, volume, tick, point, period):
        return helper(open), (open < low)

    return signal


def signal_calls_callback(callback):
    @njit(nogil=True)
    def signal(open, high, low, close, volume, tick, point, period):
        return (open > callback(period)), (open < low)

    return signal


def wrapper_around(callee):
    @njit(nogil=True)
    def inner(open):
        return callee(open)

    return inner


def callback_wrapper(callback):
    @njit(nogil=True)
    def inner(value):
        return callback(value)

    return inner


helper_module = ModuleType("helper_module")


@njit(nogil=True)
def signal_through_module(open, high, low, close, volume, tick, point, period):
    return helper_module.bad(open), (open < low)


@njit(nogil=True)
def cycle_a(open):
    if open[0] > 0:
        return cycle_b(open)
    return open > 0


@njit(nogil=True)
def cycle_b(open):
    if open[0] > 0:
        return cycle_a(open)
    return open < 0


@njit(nogil=True)
def self_recursive(open):
    if open[0] > 0:
        return self_recursive(open)
    return open > 0


@njit(nogil=True)
def recursive_signal(open, high, low, close, volume, tick, point, period):
    return cycle_a(open) & self_recursive(open), (open < low)


def test_numba_version_is_pinned():
    message = f"function_check relies on Numba internals verified for 0.68.1; installed Numba is {numba.__version__}. Re-verify function_check."
    assert numba.__version__ == NUMBA_VERSION == "0.68.1", message


@pytest.mark.parametrize(
    "signal,reason,contains",
    [
        (plain_signal, "not_numba", ("@njit",)),
        (missing_nogil_signal, "missing_nogil", ("nogil",)),
        (forceobj_signal, "missing_nopython", ("nopython",)),
        (objmode_signal, "missing_nopython", ("nopython",)),
        (parallel_signal, "parallel_enabled", ("parallel",)),
        (fastmath_signal, "fastmath_enabled", ("fastmath",)),
        (compile_fail_signal, "compile_failed", ("tolist",)),
        (short_signal, "wrong_arguments", ("8",)),
        (one_array_signal, "wrong_return", ("2",)),
        (wrong_dtype_signal, "wrong_return", ("boolean",)),
    ],
)
def test_bad_signal_is_refused(signal, reason, contains):
    expect_refusal(make_strategy(signal), reason, contains)


def test_compile_error_is_short_and_clean():
    error = expect_refusal(
        make_strategy(compile_fail_signal), "compile_failed", ("tolist",)
    )
    text = str(error)
    assert "\x1b" not in text
    assert len(text) < 500


def test_own_exit_needs_four_arrays():
    check_signal(make_strategy(good_exit_signal, own_exit=True))
    expect_refusal(make_strategy(good_signal, own_exit=True), "wrong_return", ("4",))


def test_float_parameter_accepted():
    check_signal(make_strategy(good_float_signal, params=(spec(type="float"),)))


def test_valid_allocating_and_raising_signal_accepted():
    check_signal(make_strategy(alloc_raise_signal))


def test_called_helper_without_nogil_accepted():
    check_signal(make_strategy(signal_calls_no_nogil))


@pytest.mark.parametrize(
    "helper,reason,name",
    [
        (bad_parallel, "called_parallel", "base_helper"),
        (bad_fastmath, "called_fastmath", "base_helper"),
        (bad_objmode, "called_object_mode", "bad_objmode"),
    ],
)
@pytest.mark.parametrize("depth", [1, 2])
def test_called_fault_refused_at_any_depth(helper, reason, name, depth):
    target = helper if depth == 1 else wrapper_around(helper)
    expect_refusal(make_strategy(signal_from(target)), reason, (name,))


@pytest.mark.parametrize("depth", [1, 2])
def test_callback_fault_refused_at_any_depth(depth):
    target = bad_callback if depth == 1 else callback_wrapper(bad_callback)
    expect_refusal(
        make_strategy(signal_calls_callback(target)),
        "called_python_callback",
        ("bad_callback",),
    )


def test_fault_reached_through_module_attribute_refused(monkeypatch):
    monkeypatch.setattr(helper_module, "bad", bad_parallel, raising=False)
    monkeypatch.setitem(sys.modules, "helper_module", helper_module)
    expect_refusal(
        make_strategy(signal_through_module), "called_parallel", ("base_helper",)
    )


def broken_inspection(self, signature=None):
    raise RuntimeError("no code")


@pytest.mark.parametrize(
    "inspection", [broken_inspection, lambda self, signature=None: ""]
)
def test_unreadable_compiled_code_is_refused(monkeypatch, inspection):
    monkeypatch.setattr(type(good_signal), "inspect_llvm", inspection)
    expect_refusal(make_strategy(good_signal), "check_unavailable", ("base_signal",))


def test_cycles_and_recursion_accepted():
    check_signal(make_strategy(recursive_signal))


def test_cache_enabled_refused_without_writing_disk(tmp_path):
    source = (
        "from numba import njit\n"
        "@njit(nogil=True, cache=True)\n"
        "def signal(open, high, low, close, volume, tick, point, period):\n"
        "    return (open > high), (open < low)\n"
    )
    source_path = tmp_path / "cached_sample.py"
    source_path.write_text(source, encoding="utf-8")
    module_spec = importlib.util.spec_from_file_location("cached_sample", source_path)
    module = importlib.util.module_from_spec(module_spec)
    sys.modules["cached_sample"] = module
    try:
        module_spec.loader.exec_module(module)
        expect_refusal(make_strategy(module.signal), "cache_enabled", ("cache=True",))
        assert not list(tmp_path.rglob("*.nbi"))
        assert not list(tmp_path.rglob("*.nbc"))
    finally:
        sys.modules.pop("cached_sample", None)


def test_called_cache_enabled_refused_without_writing_disk(tmp_path):
    source = (
        "from numba import njit\n"
        "@njit(nogil=True, cache=True)\n"
        "def helper(open):\n"
        "    return open > 0\n"
        "@njit(nogil=True)\n"
        "def signal(open, high, low, close, volume, tick, point, period):\n"
        "    return helper(open), (open < low)\n"
    )
    source_path = tmp_path / "cached_helper.py"
    source_path.write_text(source, encoding="utf-8")
    module_spec = importlib.util.spec_from_file_location("cached_helper", source_path)
    module = importlib.util.module_from_spec(module_spec)
    sys.modules["cached_helper"] = module
    try:
        module_spec.loader.exec_module(module)
        expect_refusal(
            make_strategy(module.signal),
            "called_cache_enabled",
            ("helper", "cache=True"),
        )
        assert not list(tmp_path.rglob("*.nbi"))
        assert not list(tmp_path.rglob("*.nbc"))
    finally:
        sys.modules.pop("cached_helper", None)


def test_valid_strategy_still_accepted_after_refusal():
    data = [np.array([1, 2, 3], dtype=np.int64) for _ in range(5)]
    before = good_signal(*data, 5, 1, 1)
    expect_refusal(make_strategy(parallel_signal), "parallel_enabled")
    check_signal(make_strategy(good_signal))
    after = good_signal(*data, 5, 1, 1)
    assert all((left == right).all() for left, right in zip(before, after))
